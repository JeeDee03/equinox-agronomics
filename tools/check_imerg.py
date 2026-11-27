"""Reproduce the fixed-point IMERG/POWER forcing cross-check, or refresh its source subsets."""
import argparse
from calendar import monthrange
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date
import gzip
import hashlib
import io
import json
import math
import random
from pathlib import Path
from statistics import fmean, median
import time
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'data/validation'
DAYS = DEST / 'imerg-daily.csv.gz'
API = 'https://climateserv.servirglobal.net/api/'
DOC = 'https://climateserv.servirglobal.net/develop-api'
TECH = 'https://gpm.nasa.gov/resources/documents/imerg-v07-technical-documentation'
# The coordinate is on a four-cell intersection of the 0.1-degree grid. Include
# only the four central pixels, symmetrically, without changing the fixed site.
BOUNDS = (-95.8999, 41.6001, -95.7001, 41.7999)


def get(method, params):
    url = API + method + '/?' + urlencode(params)
    for attempt in range(4):
        try:
            with urlopen(url, timeout=100) as response:
                return json.loads(response.read()), url
        except (OSError, ValueError):
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def fetch_block(start, cache):
    end = min(2025, start + 4)
    west, south, east, north = BOUNDS
    ring = [[west,south],[east,south],[east,north],[west,north],[west,south]]
    params = dict(datatype=226, begintime=f'01/01/{start}', endtime=f'12/31/{end}',
                  intervaltype=0, operationtype=5, geometry=json.dumps(dict(type='Polygon', coordinates=[ring])))
    source = API + 'submitDataRequest/?' + urlencode(params)
    path = cache / f'imerg-{start}-{end}.json'
    if path.exists():
        payload = json.loads(path.read_text())
    else:
        job_file = path.with_suffix('.job')
        if job_file.exists():
            job = job_file.read_text()
        else:
            result, _ = get('submitDataRequest', params)
            if not isinstance(result, list) or len(result) != 1:
                raise ValueError(f'Unexpected submission response for {start}: {result}')
            job = result[0]
            job_file.write_text(job)
        print(f'ClimateSERV {start}–{end}: {job}', flush=True)
        for _ in range(300):
            progress, _ = get('getDataRequestProgress', {'id':job})
            pct = float(progress[0])
            if pct >= 100:
                break
            if pct < 0:
                job_file.unlink(missing_ok=True)
                raise ValueError(f'ClimateSERV rejected or expired job {job}. Run --refresh again.')
            time.sleep(6)
        else:
            raise TimeoutError(f'ClimateSERV still processing job {job}. Run --refresh to resume.')
        payload, _ = get('getDataFromRequest', {'id':job})
        if not isinstance(payload.get('data'), list):
            raise ValueError(f'Missing data in ClimateSERV response for {start}')
        path.write_text(json.dumps(payload))
    if (payload['datatype'],payload['intervaltype'],payload['operationtype']) != (226,0,5):
        raise ValueError('Unexpected ClimateSERV measure or aggregation')
    values = {}
    for row in payload['data']:
        day = date(int(row['year']),int(row['month']),int(row['day']))
        if day in values or not start <= day.year <= end:
            raise ValueError('Duplicate or unexpected ClimateSERV day')
        mm = row['value']['avg']
        # Ignore entirely/partially missing footprints, retain genuine zero precipitation.
        if mm is not None and math.isfinite(mm) and 0 <= mm and row.get('NaN',0) == 0:
            values[day] = float(mm)
    return values, {'start_year':start,'end_year':end,'valid_days':len(values),'request':source,
                    'job_id':payload['uid'],'cached_json_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def refresh(cache):
    cache.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        blocks = list(pool.map(lambda year: fetch_block(year,cache), range(2001,2026,5)))
    stream = io.StringIO(newline='')
    w = csv.writer(stream,lineterminator='\n')
    w.writerow(['date','imerg_mm'])
    for rows,_ in blocks:
        for day, rain in sorted(rows.items()):
            w.writerow([day.isoformat(),format(rain,'.12g')])
    if not any(rows for rows,_ in blocks):
        raise ValueError('No valid IMERG data')
    DAYS.write_bytes(gzip.compress(stream.getvalue().encode(),mtime=0))
    manifest = {'service':DOC,'product':'NASA IMERG V07 Late daily precipitation, datatype 226',
                'units':'mm/day','site_lat_lon':[41.7,-95.8],'footprint_west_south_east_north':BOUNDS,
                'footprint_aggregation':'Arithmetic mean across the central four nominal 0.1-degree cells',
                'subsets':[provenance for _,provenance in blocks], 'csv_gz_sha256':hashlib.sha256(DAYS.read_bytes()).hexdigest()}
    (DEST/'imerg-source.json').write_text(json.dumps(manifest,indent=2)+'\n')


def midranks(values):
    indices = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.] * len(values)
    tie_sizes = []
    i = 0
    while i < len(indices):
        j = i + 1
        while j < len(indices) and values[indices[j]] == values[indices[i]]:
            j += 1
        for idx in indices[i:j]:
            ranks[idx] = (i + 1 + j) / 2
        tie_sizes.append(j - i)
        i = j
    return ranks,tie_sizes


def year_block_check(rows):
    # Reorder whole years to preserve the seasonal cycle and within-year dependence.
    # A multi-year persistent trend remains a limit of this exchangeability check.
    groups = defaultdict(list)
    for row in rows:
        if row['imerg_to_power_ratio'] is not None:
            groups[row['month'][:4]].append(row)
    years = [group for _,group in sorted(groups.items()) if len(group) == 12]
    flat = [row for group in years for row in group]
    first_post = sum(row['month'] < '2014-06' for row in flat)
    n = len(flat)
    if min(first_post,n-first_post) < 12 or len(years)<4:
        return {'status':'Insufficient whole calendar years with nonzero POWER monthly rainfall'}
    ranks,_ = midranks([row['imerg_to_power_ratio'] for row in flat])
    rank_years = [ranks[i:i+12] for i in range(0,n,12)]

    def departures(series):
        total = 0.
        peak = boundary = 0.
        for i,rank in enumerate(series,1):
            total += rank
            size = abs(2*total - i*(n+1))
            peak = max(peak,size)
            if i == first_post:
                boundary = size
        return boundary,peak

    boundary,peak = departures(ranks)
    a = b = 0
    permutations = 1999
    rng = random.Random(20140601)
    for _ in range(permutations):
        rng.shuffle(rank_years)
        fixed,unknown = departures([v for group in rank_years for v in group])
        a += fixed >= boundary
        b += unknown >= peak
    return {'complete_years':len(years),'permutations':permutations,'seed':20140601,
            'mann_whitney_year_block_p':(1+a)/(1+permutations), 'pettitt_year_block_p':(1+b)/(1+permutations)}


def break_screen(rows):
    rows = [r for r in rows if r['imerg_to_power_ratio'] is not None]
    ratios = [r['imerg_to_power_ratio'] for r in rows]
    n = len(rows)
    n1 = sum(r['month'] < '2014-06' for r in rows)
    n2 = n - n1
    if min(n1,n2) < 12:
        return {'status':'Insufficient comparable months on both sides of June 2014','pre_months':n1,'post_months':n2}
    ranks,ties = midranks(ratios)
    u = sum(ranks[:n1]) - n1*(n1+1)/2
    variance = n1*n2/12 * ((n+1) - sum(t**3-t for t in ties)/(n*(n-1)))
    deviation = abs(u - n1*n2/2)
    p_mw = math.erfc(max(0.,deviation-.5)/math.sqrt(2*variance)) if variance else 1.
    ranked_sum = 0.
    positions = []
    for t,rank in enumerate(ranks[:-1],start=1):
        ranked_sum += rank
        positions.append(abs(2*ranked_sum - t*(n+1)))
    k = max(positions)
    j = positions.index(k)
    p_pet = min(1.,2*math.exp(-6*k*k/(n**3+n**2)))
    return {'pre_months':n1, 'post_months':n2, 'pre_median_ratio':median(ratios[:n1]),
            'post_median_ratio':median(ratios[n1:]), 'mann_whitney_u':u, 'mann_whitney_two_sided_p_nominal':p_mw,
            'pettitt_k':k, 'pettitt_split_after_month':rows[j]['month'], 'pettitt_p_nominal':p_pet,
            'nominal_break_flag_0_05':min(p_mw,p_pet)<.05, 'whole_year_block_sensitivity':year_block_check(rows),
            'interpretation':'Mann–Whitney tests the prespecified June 2014 division. Pettitt screens any one change within the same series. Monthly serial dependence and seasonality can affect these nominal p-values. A detected difference cannot identify a sensor discontinuity, and a non-rejection cannot establish continuity.'}


def summarize(rows):
    if not rows:
        return {'months':0}
    model = [r['power_mm'] for r in rows]
    sat = [r['imerg_mm'] for r in rows]
    residuals = [x-y for x,y in zip(model,sat)]
    mean_power, mean_imerg = fmean(model), fmean(sat)
    corr_num = sum((v-mean_power)*(w-mean_imerg) for v,w in zip(model,sat))
    corr_den = math.sqrt(sum((v-mean_power)**2 for v in model)*sum((w-mean_imerg)**2 for w in sat))
    return {'months':len(rows),'from':rows[0]['month'],'through':rows[-1]['month'],
            'mean_power_mm_month':mean_power,'mean_imerg_mm_month':mean_imerg,
            'power_minus_imerg_mean_bias_mm_month':fmean(residuals),'rmse_mm_month':math.sqrt(fmean(x*x for x in residuals)),
            'precipitation_total_ratio_imerg_to_power':sum(sat)/sum(model) if sum(model)>0 else None,
            'correlation':corr_num/corr_den if corr_den else None}


def compare():
    source = json.loads((DEST/'imerg-source.json').read_text())
    if hashlib.sha256(DAYS.read_bytes()).hexdigest() != source['csv_gz_sha256']:
        raise ValueError('Bundled IMERG daily file does not match its manifest')
    power = defaultdict(dict)
    imerg = defaultdict(dict)
    for file,dest,field in ((ROOT/'data/power-daily.csv.gz',power,'precip_mm'),(DAYS,imerg,'imerg_mm')):
        with gzip.open(file,'rt') as stream:
            for row in csv.DictReader(stream):
                day = date.fromisoformat(row['date'])
                group = dest[(day.year,day.month)]
                value = float(row[field])
                if day.day in group or not math.isfinite(value) or value<0:
                    raise ValueError(f'Invalid or duplicate {file.name} sample for {day}')
                group[day.day] = value
    rows = []
    missing = []
    for yr in range(2001,2026):
        for mo in range(1,13):
            key = yr,mo
            label = f'{yr}-{mo:02d}'
            expect = set(range(1,monthrange(yr,mo)[1]+1))
            if set(imerg[key])!=expect or set(power[key])!=expect:
                missing.append({'month':label,'expected_days':len(expect),'power_days':len(power[key]),'imerg_days':len(imerg[key])})
                continue
            p = sum(power[key].values())
            s = sum(imerg[key].values())
            rows.append({'month':label,'paired_days':len(expect),'power_mm':p,'imerg_mm':s,'imerg_to_power_ratio':s/p if p>0 else None})
    if not rows:
        raise ValueError('No complete matching month in the requested period')
    with (DEST/'imerg-power-monthly.csv').open('w',newline='') as out:
        writer = csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    train = [r for r in rows if r['month']<'2021-01']
    holdout = [r for r in rows if r['month']>='2021-01']
    result = {'scope':'Regional precipitation intercomparison at the fixed coordinate. No precipitation correction or parameter fit; not an EI30 estimate or field validation.',
              'site_lat_lon':[41.7,-95.8],'period_requested':['2001-01','2025-12'],'source_manifest':'imerg-source.json',
              'holdout_rule':'Five recent complete calendar years 2021–2025 withheld from the prespecified transition diagnostic.',
              'units':'mm per calendar month, after summing only complete, paired daily records',
              'time_support':'IMERG daily UTC vs POWER local solar days. Day boundaries can shift precipitation across a calendar-month boundary.',
              'footprint':source['footprint_aggregation'],'break_reference':TECH,'service':DOC,
              'all':summarize(rows),'pre_holdout':summarize(train),'holdout':summarize(holdout),'transition_test_pre_holdout':break_screen(train),
              'incomplete_months':missing}
    (DEST/'imerg-power-check.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:result[k] for k in ('all','holdout','transition_test_pre_holdout')},indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh',action='store_true',help='Retrieve NASA ClimateSERV subsets before regenerating statistics.')
    parser.add_argument('--cache',type=Path,default=ROOT/'.fieldshift-cache/imerg-sources')
    args = parser.parse_args()
    if args.refresh:
        refresh(args.cache)
    compare()
