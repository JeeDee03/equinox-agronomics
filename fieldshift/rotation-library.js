/* Rotation library for the coordinate screen: the same crop catalogue, strategy
   templates and filters as fieldshift/suitability.py and fieldshift/candidates.py.
   tests/test_rotation_library.js checks both give identical candidates. */
const RotationLibrary = (() => {
  const OUTCOMES = ['pass', 'flag', 'fail'];
  const PASS = 0.5, MARGINAL = 0.0;
  const worse = (a, b) => OUTCOMES.indexOf(b) > OUTCOMES.indexOf(a) ? b : a;
  const cmp = (a, b) => { for (let i = 0; i < Math.min(a.length, b.length); i++) { if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; } return a.length - b.length; };
  const key = cycle => cycle.join('-');
  const pyFloat = x => Number.isInteger(x) ? x.toFixed(1) : String(x);  // matches Python's float formatting

  function trapezoid(x, low, optLow, optHigh, high) {
    if (x <= low || x >= high) return 0;
    if (x < optLow) return (x - low) / (optLow - low);
    if (x > optHigh) return (high - x) / (high - optHigh);
    return 1;
  }

  /* days: [{t (ms UTC), low, high, rain}] -> monthly normals over the last complete years. */
  function climateNormals(days, years = 30) {
    const byYear = new Map();
    for (const d of days) { const y = new Date(d.t).getUTCFullYear(); byYear.set(y, (byYear.get(y) || 0) + 1); }
    const keep = [...byYear].filter(([, n]) => n >= 365).map(([y]) => y).sort((a, b) => a - b).slice(-years);
    const set = new Set(keep), tavg = Array.from({length: 12}, () => []), tmin = Array.from({length: 12}, () => []);
    const rain = new Map();
    for (const d of days) {
      const dt = new Date(d.t), y = dt.getUTCFullYear(), m = dt.getUTCMonth();
      if (!set.has(y)) continue;
      tavg[m].push((d.low + d.high) / 2); tmin[m].push(d.low);
      rain.set(y * 12 + m, (rain.get(y * 12 + m) || 0) + d.rain);
    }
    const mean = a => a.reduce((s, x) => s + x, 0) / a.length;
    const precip = Array.from({length: 12}, (_, m) => mean(keep.map(y => rain.get(y * 12 + m) || 0)));
    return {years: [keep[0], keep[keep.length - 1]], tavg_c: tavg.map(mean), tmin_c: tmin.map(mean),
      precip_mm: precip, annual_precip_mm: precip.reduce((s, x) => s + x, 0)};
  }

  function create(catalogue, strategyBook) {
    const crops = catalogue.crops;
    const role = c => crops[c].role;

    function evaluate(crop, normals, {irrigation = false, soilPh = null} = {}) {
      const spec = crops[crop], e = spec.ecocrop;
      let months = e.gmin !== e.gmax ? Math.max(1, Math.ceil((e.gmin + 30) / 30)) : Math.max(1, Math.round(e.gmin / 30));
      months = Math.min(months, 12);
      const temp = normals.tavg_c.map(t => trapezoid(t, e.tmin, e.topmn, e.topmx, e.tmax));
      const frost = normals.tmin_c.map(t => t - 5 <= e.ktmp ? 0 : 1);
      const total = normals.annual_precip_mm;
      const rain = irrigation ? (total <= e.ropmx ? 1 : trapezoid(total, -1, 0, e.ropmx, e.rmax))
        : trapezoid(total, e.rmin, e.ropmn, e.ropmx, e.rmax);
      let best = -1, start = null, limit = null;
      for (let m = 0; m < 12; m++) {
        const w = Array.from({length: months}, (_, k) => (m + k) % 12);
        const t = Math.min(...w.map(i => temp[i])), f = Math.min(...w.map(i => frost[i]));
        const score = Math.min(t, f, rain);
        if (score > best) {
          best = score; start = m + 1;
          limit = rain === score && rain < 1 ? 'rainfall' : f === 0 ? 'frost' : t < 1 ? 'temperature' : null;
        }
      }
      const reasons = [];
      let status = best >= PASS ? 'suitable' : best > MARGINAL ? 'marginal' : 'unsuitable';
      const f0 = x => x.toFixed(0);
      if (limit === 'rainfall') reasons.push(`Annual rainfall ${f0(total)} mm against ECOCROP ${f0(e.rmin)}-${f0(e.rmax)} mm` + (total < e.ropmn ? ` (optimum from ${f0(e.ropmn)})` : ''));
      else if (limit === 'frost') reasons.push(`Killing temperature ${f0(e.ktmp)} C reached in every ${months}-month season`);
      else if (limit === 'temperature') reasons.push(`Mean temperature outside the ${f0(e.topmn)}-${f0(e.topmx)} C optimum in the best ${months}-month season`);
      const winter = spec.winter_survival;
      if (winter) {
        const coldest = normals.tavg_c.indexOf(Math.min(...normals.tavg_c));
        if (normals.tavg_c[coldest] > winter.vernalization_max_coldest_month_mean_c) {
          best = 0; status = 'unsuitable'; reasons.push('No cold month for vernalization');
        } else if (normals.tmin_c[coldest] < winter.risk_below_coldest_month_mean_min_c) {
          reasons.push(`Winterkill risk: coldest-month mean minimum ${f0(normals.tmin_c[coldest])} C; needs a hardy variety and snow-trapping residue`);
          if (status === 'suitable') status = 'marginal';
        }
      }
      if (soilPh !== null && soilPh !== undefined && !(e.ph_min <= soilPh && soilPh <= e.ph_max)) {
        if (status === 'suitable') status = 'marginal';
        reasons.push(`Soil pH ${soilPh.toFixed(1)} outside the ECOCROP range ${pyFloat(e.ph_min)}-${pyFloat(e.ph_max)}; check variety and liming`);
      }
      return {crop, score: Math.round(Math.max(best, 0) * 1000) / 1000, status, season_months: months,
        best_start_month: best > 0 ? start : null, reasons};
    }

    function localPool(normals, options = {}) {
      return Object.keys(crops).map(c => evaluate(c, normals, options)).sort((a, b) => b.score - a.score);
    }

    const phases = c => c.map((_, i) => c.slice(i).concat(c.slice(0, i)));
    const canonical = c => phases(c).sort(cmp)[0];

    function rotationIssue(cycle) {
      const n = cycle.length;
      if (!n || n > 4 || cycle.some(c => !crops[c])) return 'Unknown crop or unsupported cycle length';
      if (n === 1 && cycle[0] === 'maize') return null;
      for (let i = 1; i < n; i++) if (n % i === 0 && key(Array.from({length: n / i}, () => cycle.slice(0, i)).flat()) === key(cycle)) return 'Repeated copy of a shorter cycle';
      if (cycle.some(c => cycle.filter(x => x === c).length / n > .75)) return 'Crop share exceeds 75%';
      for (let i = 0; i < n; i++) {
        const crop = cycle[i], gap = crops[crop].return_interval_years;
        for (let j = 1; j <= gap; j++) if (cycle[((i - j) % n + n) % n] === crop) return 'Minimum crop return interval violated';
        if ([1, 2].every(j => crops[cycle[(i + j) % n]].family === crops[crop].family)) return 'Three consecutive crops of one family';
      }
      return null;
    }

    function operations(plan) {
      const ops = new Set(['cash_crop_planting']);
      if (plan.cycle.some(c => c !== 'alfalfa')) ops.add('grain_harvest');
      if (plan.cycle.includes('alfalfa')) ops.add('hay_cutting_and_baling');
      ops.add(plan.tillage === 'no_till' ? 'direct_seeding' : 'conventional_tillage');
      if (plan.cover !== 'none') { ops.add('cover_termination'); ops.add('cover_drilling'); }
      if (plan.cover === 'early_rye' || plan.cover === 'early_rye_green') ops.add('interseeding');
      if (plan.alpha < 1) ops.add('irrigation');
      return [...ops].sort();
    }

    function cycles(strategy, cur, pool) {
      const byRole = {};
      for (const c of pool) (byRole[role(c)] = byRole[role(c)] || []).push(c);
      const rule = strategy.rule;
      if (['current', 'add_cover', 'no_till'].includes(rule)) return [cur];
      if (rule === 'replace_role') {
        const out = [];
        cur.forEach((c, i) => {
          if (role(c) !== strategy.replace) return;
          for (const r of strategy.with_roles) for (const crop of byRole[r] || []) {
            const next = cur.map((x, k) => k === i ? crop : x);
            if (next.filter(x => role(x) === strategy.replace).length >= (strategy.keep_at_least || 0)) out.push(next);
          }
        });
        if (key(cur) === 'maize') for (const r of strategy.with_roles) for (const crop of byRole[r] || []) out.push(['maize', crop]);
        return out;
      }
      if (rule === 'drop_role') {
        const idx = cur.map((c, i) => role(c) === strategy.role ? i : -1).filter(i => i >= 0);
        if (idx.length > (strategy.keep_at_least || 0)) return idx.map(i => cur.filter((_, k) => k !== i));
        if (cur.length === 1) return (strategy.fallback_roles || []).flatMap(r => (byRole[r] || []).map(c => cur.concat([c])));
        return [];
      }
      if (rule === 'insert_after') {
        const out = [];
        cur.forEach((c, i) => {
          if (!strategy.after_roles.includes(role(c))) return;
          for (const r of strategy.insert_roles) for (const crop of byRole[r] || []) {
            out.push(cur.slice(0, i + 1).concat([crop], cur.slice(i + 1)));
            if (strategy.also_replace) { const j = (i + 1) % cur.length; if (j !== i) out.push(cur.map((x, k) => k === j ? crop : x)); }
          }
        });
        return out;
      }
      if (rule === 'fixed') {
        const out = [];
        for (const roles of strategy.cycles_by_role) {
          let combos = [[]];
          for (const r of roles) combos = combos.flatMap(p => (byRole[r] || []).map(c => p.concat([c])));
          out.push(...combos);
        }
        return out;
      }
      throw Error('Unknown strategy rule ' + rule);
    }

    const answer = (map, k) => { const v = (map || {})[k]; return v === true || v === false ? v : 'unknown'; };
    const words = s => s.replaceAll('_', ' ');

    function filters(plan, answers, suit) {
      const out = {};
      const issue = rotationIssue(plan.cycle);
      out.agronomic = issue ? ['fail', [issue]] : ['pass', []];
      let climate = ['pass', []], water = ['pass', []], soil = ['pass', []];
      const crops_ = [...new Set(plan.cycle)].sort();
      for (const [seg, bySeg] of Object.entries(suit)) for (const crop of crops_) {
        const s = bySeg[crop], reasons = s.reasons.map(r => `${crop} (${seg}): ${r}`);
        const rain = reasons.filter(r => r.includes('rainfall')), ph = reasons.filter(r => r.includes('pH'));
        const other = reasons.filter(r => !rain.includes(r) && !ph.includes(r));
        if (s.status === 'unsuitable' && !ph.length) {
          if (rain.length) water = ['fail', water[1].concat(rain)]; else climate = ['fail', climate[1].concat(other)];
        } else if (s.status === 'marginal' || reasons.length) {
          if (rain.length) water = [worse(water[0], 'flag'), water[1].concat(rain)];
          if (other.length && s.score < PASS) climate = [worse(climate[0], 'flag'), climate[1].concat(other)];
          if (ph.length) soil = [worse(soil[0], 'flag'), soil[1].concat(ph)];
        }
      }
      out.climate_window = climate; out.water = water; out.soil = soil;
      if (plan.alpha < 1 && answers.irrigation_access === 'no') out.water = ['fail', out.water[1].concat(['Irrigated plan without irrigation access'])];
      let equip = 'pass', er = [];
      for (const op of operations(plan)) {
        const a = answer(answers.equipment, op);
        if (a === false) { equip = 'fail'; er.push(`No equipment or contractor for ${words(op)}`); }
        else if (a === 'unknown' && !['cash_crop_planting', 'grain_harvest', 'direct_seeding', 'conventional_tillage'].includes(op)) {
          equip = worse(equip, 'flag'); er.push(`Confirm equipment or a contractor for ${words(op)}`);
        }
      }
      out.equipment = [equip, er];
      let market = 'pass', mr = [];
      const current = new Set(answers.current.cycle);
      for (const crop of crops_) {
        let a, label;
        if (crop === 'alfalfa') { a = answers.forage_outlet === true || answers.forage_outlet === false ? answers.forage_outlet : 'unknown'; label = 'alfalfa needs livestock or a hay buyer'; }
        else { a = current.has(crop) ? true : answer(answers.markets, crop); label = `no local buyer for ${words(crop)}`; }
        if (a === false) { market = 'fail'; mr.push(label); }
        else if (a === 'unknown') { market = worse(market, 'flag'); mr.push(`Confirm a local outlet for ${words(crop)}`); }
      }
      out.market = [market, mr];
      return Object.fromEntries(Object.entries(out).map(([k, [o, r]]) => [k, {outcome: o, reasons: r}]));
    }

    function build(answers, normals, segments) {
      const cur = answers.current, irrigated = answers.irrigation_access === 'yes';
      const suit = {};
      for (const [seg, ph] of Object.entries(segments)) {
        suit[seg] = Object.fromEntries(localPool(normals, {irrigation: irrigated, soilPh: ph}).map(r => [r.crop, r]));
      }
      const pool = Object.keys(crops).filter(c => Object.values(suit).every(s => s[c].status !== 'unsuitable' || s[c].reasons.some(r => r.includes('pH'))));
      const allowed = new Set(strategyBook.appetite[answers.change_appetite || 'moderate']);
      const till = cur.tillage, alpha = cur.irrigation_alpha === undefined ? 1 : cur.irrigation_alpha;
      const seen = new Set(), out = [];
      const add = (cycle, cover, tillage, a, s, roleName = 'candidate') => {
        cycle = canonical(cycle);
        const k = [key(cycle), cover, tillage, a].join('|');
        if (seen.has(k)) return;
        seen.add(k);
        const verdict = filters({cycle, cover, tillage, alpha: a}, answers, suit);
        out.push({cycle, cover, tillage, irrigation_alpha: a, strategy: s.id, strategy_label: s.label, change: s.change,
          goals: s.goals, why: s.why, role: roleName, eligible: Object.values(verdict).every(v => v.outcome !== 'fail'), filters: verdict});
      };
      for (const s of strategyBook.strategies) {
        if (!allowed.has(s.change)) continue;
        for (const cycle of cycles(s, cur.cycle, pool)) {
          if (s.rule === 'add_cover') {
            for (const cover of s.covers) {
              if (cover === 'early_rye_green' && !cycle.includes('maize')) continue;
              if (cover !== cur.cover) add(cycle, cover, till, alpha, s);
            }
          } else if (s.rule === 'no_till') {
            if (till !== 'no_till') add(cycle, cur.cover, 'no_till', alpha, s);
          } else {
            add(cycle, cur.cover, till, alpha, s);
            if (s.rule !== 'current' && till !== 'no_till') add(cycle, cur.cover, 'no_till', alpha, s);
          }
        }
        if (s.id === 'current' && irrigated && alpha === 1) {
          add(cur.cycle, cur.cover, till, 0.5, {...s, id: 'add_irrigation', label: 'Same crops with irrigation', change: 'moderate',
            goals: ['risk', 'profit'], why: 'Irrigation is available; compare its return against the rainfed system.'});
        }
      }
      const comp = {id: 'comparator', label: 'Comparator', change: 'none', goals: [], why: strategyBook.comparators.about};
      for (const cycle of strategyBook.comparators.cycles) add(cycle, cur.cover, till, alpha, comp, 'comparator');
      const pr = answers.priorities || [], changes = ['none', 'small', 'moderate', 'large'];
      const rank = c => {
        const hits = c.goals.filter(g => pr.includes(g)).map(g => pr.indexOf(g));
        return [c.eligible ? 0 : 1, c.role !== 'candidate' && c.strategy !== 'current' ? 1 : 0, hits.length ? Math.min(...hits) : pr.length, changes.indexOf(c.change)];
      };
      out.sort((a, b) => cmp(rank(a), rank(b)));
      return {crop_pool: suit, usable_crops: pool, candidates: out};
    }

    return {evaluate, localPool, rotationIssue, operations, build, canonical};
  }

  return {trapezoid, climateNormals, create};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = RotationLibrary;
