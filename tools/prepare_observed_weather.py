"""Rebuild the pinned POWER historical and partial daily datasets in a separate directory."""
import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

DATA=Path(__file__).resolve().parents[1]/"data"
UNITS={"T2M_MIN":"C","T2M_MAX":"C","T2MDEW":"C","RH2M":"%","WS2M":"m/s",
       "ALLSKY_SFC_SW_DWN":"MJ/m^2/day","PRECTOTCORR":"mm/day","PS":"kPa"}
ENDPOINT="https://power.larc.nasa.gov/api/temporal/daily/point"
COLUMNS=["date","tmin_c","tmax_c","precip_mm","et0_mm","rhmean_percent","dewpoint_c",
         "solar_mj_m2","wind_2m_m_s","pressure_kpa"]


def derive(date,p,elevation):
    low,high=p["T2M_MIN"],p["T2M_MAX"]
    mean=(low+high)/2
    solar,wind,pressure=p["ALLSKY_SFC_SW_DWN"],p["WS2M"],p["PS"]
    if high<low or min(solar,wind,p["PRECTOTCORR"])<0 or pressure<=0:
        raise ValueError(f"Invalid meteorology on {date}")
    def sat(temp):return .6108*math.exp(17.27*temp/(temp+237.3))
    es=(sat(high)+sat(low))/2
    ea=min(es,sat(p["T2MDEW"]))
    delta=4098*sat(mean)/(mean+237.3)**2
    gamma=.000665*pressure
    j=date.timetuple().tm_yday
    phi=math.radians(41.7)
    distance=1+.033*math.cos(2*math.pi*j/365)
    decl=.409*math.sin(2*math.pi*j/365-1.39)
    sunset=math.acos(-math.tan(phi)*math.tan(decl))
    ra=24*60/math.pi*.0820*distance*(sunset*math.sin(phi)*math.sin(decl)+math.cos(phi)*math.cos(decl)*math.sin(sunset))
    rso=(.75+2e-5*elevation)*ra
    cloud=max(0,1.35*min(1,solar/rso)-.35)
    outgoing=4.903e-9*((high+273.16)**4+(low+273.16)**4)/2*(.34-.14*math.sqrt(ea))*cloud
    net=.77*solar-outgoing
    et=(.408*delta*net+gamma*900/(mean+273)*wind*(es-ea))/(delta+gamma*(1+.34*wind))
    return [date.isoformat(),low,high,p["PRECTOTCORR"],max(0,et),p["RH2M"],p["T2MDEW"],solar,wind,pressure]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir",type=Path,required=True,help="Raw archived responses or destination for fresh downloads.")
    parser.add_argument("--output",type=Path,required=True,help="Destination for regenerated derived datasets.")
    parser.add_argument("--download",action="store_true",help="Fetch a published POWER response if its local file is absent.")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    args.raw_dir.mkdir(parents=True,exist_ok=True)
    schema=json.loads((DATA/"power-provenance.json").read_text())
    all_rows={};sources=[]
    for item in schema["original_responses"]:
        path=args.raw_dir/item["file"]
        parts=path.stem.split("-")
        start=f"{parts[-2]}0101"
        end="20261115" if parts[-1]=="current" else f"{parts[-1]}1231"
        qs=urlencode({"community":"AG","latitude":41.7,"longitude":-95.8,"start":start,"end":end,"format":"JSON",
                      "time-standard":"LST","parameters":",".join(UNITS)})
        if not path.exists():
            if not args.download:raise FileNotFoundError(f"Missing {path}. Use --download to retrieve it.")
            with urlopen(Request(ENDPOINT+"?"+qs,headers={"User-Agent":"EquinoxAgronomics crop model"}),timeout=90) as r:
                body=r.read()
            json.loads(body)
            path.write_bytes(body)
        raw=path.read_bytes();payload=json.loads(raw)
        source_hash=hashlib.sha256(raw).hexdigest()
        sources.append({"file":path.name,"url":ENDPOINT+"?"+qs,"sha256":source_hash,
                        "matches_frozen_response":source_hash==item["sha256"]})
        for var,unit in UNITS.items():
            if payload["parameters"][var]["units"]!=unit:raise ValueError(f"Unexpected {var} units.")
        lon,lat,elev=payload["geometry"]["coordinates"]
        if (lat,lon)!=(41.7,-95.8):raise ValueError("Unexpected weather coordinates.")
        series=payload["properties"]["parameter"]
        for key in sorted(series["T2M_MIN"]):
            values={var:series[var][key] for var in UNITS}
            if key<"19840101" or any(v==payload["header"]["fill_value"] or not math.isfinite(v) for v in values.values()):continue
            date=dt.datetime.strptime(key,"%Y%m%d").date()
            if key in all_rows:raise ValueError(f"Overlapping raw records on {key}")
            all_rows[key]=derive(date,values,elev)
    df=pd.DataFrame([all_rows[k] for k in sorted(all_rows)],columns=COLUMNS)
    full=df[df.date<"2026-01-01"]
    expected=pd.date_range("1984-01-01","2025-12-31").strftime("%Y-%m-%d").tolist()
    if full.date.tolist()!=expected:raise ValueError("Historical coverage is incomplete.")
    for filename,part in (("power-daily.csv.gz",full),("power-partial-2026.csv.gz",df[df.date>="2026-01-01"])):
        part.to_csv(args.output/filename,index=False,compression={"method":"gzip","mtime":0})
    (args.output/"observed-regeneration.json").write_text(json.dumps({"sources":sources,
        "full_days":len(full),"partial_days":len(df)-len(full)},indent=2)+"\n")

if __name__=="__main__":main()
