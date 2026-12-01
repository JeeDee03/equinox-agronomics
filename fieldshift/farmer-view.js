(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const packet = JSON.parse(get('farmer-data').textContent);
  const data = FarmerMatch.prepare(packet);
  const form = get('farm-form');
  const names = {maize:'Corn', soybean:'Soybean', winter_wheat:'Winter wheat', sorghum:'Sorghum', sunflower:'Sunflower', oats:'Oats', alfalfa:'Alfalfa'};
  const tillNames = {no_till:'No-till', reduced:'Reduced tillage', conventional:'Full tillage'};
  const coverNames = {none:'No cover crop', postharvest_rye:'Rye after harvest', early_rye:'Early-seeded rye', early_rye_green:'Early-seeded rye, planted green'};
  const titles = {margin:'Operating margin',water:'Irrigation',soil:'Soil carbon change',climate:'Climate resilience',erosion:'Years over erosion limit',roi:'Return per unit of irrigation'};
  const units = {margin:'$/ha/year',water:'m³/ha/year',soil:'t C/ha over 30 years',climate:'score',erosion:'of 30 historical years',roi:'$/m³'};
  const number = (n,d=0) => n.toLocaleString('en-US',{maximumFractionDigits:d});
  const precision = k => ({soil:2,climate:3,roi:3})[k] || 0;
  const nameOf = sequence => sequence.map(c => names[c] || c).join(' → ');
  const elt = (tag, text, cls) => {
    const el=document.createElement(tag);
    if (text !== undefined) el.textContent=text;
    if (cls) el.className=cls;
    return el;
  };
  const rotation = get('rotation');
  rotation.replaceChildren();
  const options = data.rotations.slice().sort((a,b)=>a.length-b.length || nameOf(a).localeCompare(nameOf(b)));
  const groups = new Map();
  for (const seq of options) {
    if (!groups.has(seq[0])) {
      const group = elt('optgroup'); group.label='Starting with '+names[seq[0]];
      rotation.append(group); groups.set(seq[0],group);
    }
    groups.get(seq[0]).append(new Option(nameOf(seq),seq.join('|')));
  }
  rotation.append(new Option('My rotation is not listed','other'));
  LivePlanner.setup();
  const library = data.library;
  const lib = library && typeof RotationLibrary !== 'undefined' ? RotationLibrary.create(library.crops, library.strategies) : null;
  const goalOf = {margin:'profit', water:'water', water_return:'water', soil:'soil', climate:'risk'};
  const yesNo = v => v === 'yes' ? true : v === 'no' ? false : 'unknown';
  function renderMarkets() {
    const box = get('markets'), current = new Set(rotation.value.split('|')), keep = {};
    for (const sel of box.querySelectorAll('select')) keep[sel.name] = sel.value;
    box.replaceChildren();
    if (!library) return;
    for (const crop of Object.keys(library.crops.crops)) {
      if (current.has(crop) || crop === 'alfalfa') continue;
      const id = 'market-' + crop, label = elt('label', names[crop] || crop); label.htmlFor = id;
      const sel = elt('select'); sel.id = id; sel.name = crop;
      for (const [v, t] of [['unknown','Not sure'],['yes','Yes'],['no','No']]) sel.append(new Option(t, v));
      sel.value = keep[crop] || 'unknown';
      box.append(label, sel);
    }
  }
  function renderPrediction(pilot) {
    const box = get('prediction');
    box.hidden = !(pilot && library && library.normals);
    if (box.hidden) return;
    const ref = data.plans.find(p => p.id === data.referenceId), obs = library.observed || {};
    const cycle = ref.id.split('.')[0].split('-');
    const seen = cycle.map(c => (names[c] || c).toLowerCase()).join(', ') + ' rotation · ' + tillNames[ref.tillage].toLowerCase() + ' · ' + coverNames[ref.cover].toLowerCase();
    get('prediction-text').textContent = obs.observed
      ? 'USDA crop maps (' + Object.keys(obs.years || {}).join(', ').replace(/^(\d+).*?(\d+)$/, '$1–$2') + ') and NASA HLS imagery show ' + seen + '.'
      : 'Reference plan for this location: ' + seen + '.';
    const pool = get('crop-pool'); pool.replaceChildren();
    const segs = library.segments || {main: null};
    for (const crop of Object.keys(library.crops.crops)) {
      const results = Object.entries(segs).map(([, ph]) => lib.evaluate(crop, library.normals, {soilPh: ph}));
      const worst = results.reduce((a, b) => ['suitable','marginal','unsuitable'].indexOf(b.status) > ['suitable','marginal','unsuitable'].indexOf(a.status) ? b : a);
      const li = elt('li', (names[crop] || crop) + (worst.status === 'suitable' ? ' ✓' : worst.status === 'marginal' ? ' ~' : ''), worst.status);
      li.title = worst.reasons.join(' ') || 'Fits the local temperature and rainfall';
      pool.append(li);
    }
  }
  function answers() {
    if (!library) return null;
    const markets = {};
    for (const sel of get('markets').querySelectorAll('select')) markets[sel.name] = yesNo(sel.value);
    return {irrigation_access: get('irrigation-access').value, priorities: [goalOf[get('priority').value]],
      change_appetite: get('appetite').value, markets, forage_outlet: yesNo(get('forage').value),
      equipment: {interseeding: yesNo(get('eq-interseeding').value), hay_cutting_and_baling: yesNo(get('eq-hay').value)}};
  }
  function liveControls(on) {
    const panel=get('live-options');panel.hidden=!on;
    for(const control of panel.querySelectorAll('input,select'))control.disabled=!on;
    const labels=on?{water:'Reduce irrigation demand',soil:'Reduce rain on low-cover days',climate:'Protect worst-season yield index'}:{water:'Use less irrigation',soil:'Preserve soil carbon',climate:'Climate resilience'};
    for(const [k,label] of Object.entries(labels))get('priority').querySelector('option[value="'+k+'"]').textContent=label;
  }
  function defaults() {
    LivePlanner.cancel();liveControls(false);
    form.reset();
    get('site-choice').value='pilot'; get('coordinate-fields').hidden=true;
    const reference = data.plans.find(p=>p.id===data.referenceId);
    rotation.value=reference.rotation.join('|');
    get('latitude').value=data.site.latitude; get('longitude').value=data.site.longitude;
    get('tillage').value=reference.tillage; get('cover').value=reference.cover;
    get('water-unit').value='mm'; get('water').value=reference.water/10;
    get('irrigation-access').value='unknown'; get('priority').value='margin';
    get('appetite').value=(library && library.answers && library.answers.change_appetite) || 'moderate';
    renderMarkets(); renderPrediction(true);
  }
  function values() {
    return {latitude:get('latitude').value,longitude:get('longitude').value,
      rotation:rotation.value.split('|'), tillage:get('tillage').value,cover:get('cover').value,
      water:get('water').value,unit:get('water-unit').value,access:get('irrigation-access').value,priority:get('priority').value,
      answers:answers()};
  }
  function table(base,alt,keys) {
    const t=elt('table',undefined,'metrics'),head=t.createTHead().insertRow(),body=t.createTBody();
    for (const title of ['Measure','Current','Option','Change']) head.append(elt('th',title));
    for (const key of keys) {
      const row=body.insertRow(), label=elt('th',titles[key]);
      label.scope='row'; label.append(elt('small',units[key])); row.append(label);
      for(const v of [base[key],alt.plan[key]]) row.append(elt('td',v==null?'—':number(v,precision(key))));
      const d=alt.delta[key], lower=key==='water'||key==='erosion';
      const rounded=d==null?null:Number(d.toFixed(precision(key)));
      row.append(elt('td',rounded==null?'—':(rounded>0?'+':'')+number(rounded,precision(key)),
                      rounded==null||rounded===0?'':((rounded>0)!==lower?'better':'worse')));
    }
    return t;
  }
  function card(base,alt,priority) {
    const p=alt.plan,article=elt('article',undefined,'plan-card'),heading=elt('div',undefined,'plan-heading');
    heading.append(elt('h3',nameOf(p.rotation)),elt('span',p.pass?'Passes checks':'Limit exceeded','status-tag'+(p.pass?'':' limit')));
    article.append(heading,elt('p',[tillNames[p.tillage],coverNames[p.cover],p.irrigated?'Irrigated':'Rainfed'].join(' · '),'plan-meta'));
    const c=p.candidate;
    if(c){
      const st=elt('p',undefined,'strategy'); st.append(elt('b',c.strategy_label+'. '),document.createTextNode(c.why)); article.append(st);
      const flags=Object.values(c.filters).filter(f=>f.outcome==='flag').flatMap(f=>f.reasons);
      if(flags.length){const ul=elt('ul',undefined,'flags');for(const f of [...new Set(flags)].slice(0,4))ul.append(elt('li','Check: '+f));article.append(ul);}
    }
    if(p.support){
      const need=Object.entries(p.support).filter(([,v])=>v);
      const labels={extra_grass_strip:'one more contour grass strip',two_extra_grass_strips:'two more contour grass strips'};
      if(need.length) article.append(elt('p','Erosion: '+need.map(([seg,v])=>v==='none sufficient'?'no tested practice keeps segment '+seg+' within the soil-loss limit':'segment '+seg+' needs '+(labels[v]||v.replaceAll('_',' '))).join('; ')+' (historical weather).','support'));
    }
    const main=[...new Set([priority,'margin','water'])];
    article.append(table(base,alt,main));
    const more=elt('details',undefined,'plan-details'); more.append(elt('summary','See all outcomes and limits'));
    more.append(table(base,alt,Object.keys(titles).filter(k=>!main.includes(k))));
    more.append(elt('p','Water return compares each irrigated plan with its own rainfed counterpart. A dash means the metric is undefined.','plan-footnote'));
    if(p.irrigated && get('irrigation-access').value==='unknown') more.append(elt('p','This option requires irrigation equipment.','plan-footnote'));
    if(p.evidence.length) more.append(elt('p',p.evidence.join('. ')+'.','plan-footnote'));
    if(p.failures.length) more.append(elt('p','Limits: '+p.failures.join('. ')+'.','plan-footnote'));
    if(p.worstFutureErosion) more.append(elt('p','Highest future erosion exceedance count: '+p.worstFutureErosion.years+' of '+p.worstFutureErosion.total+' years in '+p.worstFutureErosion.model.replaceAll("_","-").toUpperCase()+'.','plan-footnote'));
    article.append(more); return article;
  }
  function show(focus=false) {
    const profile=values();
    if(get('site-choice').value==='other' && (Number(profile.latitude)!==data.site.latitude || Number(profile.longitude)!==data.site.longitude)){
      return LivePlanner.show(profile,data,focus);
    }
    LivePlanner.cancel();
    const res=FarmerMatch.compare(data,profile);
    const ok=res.status==='ok', container=get('alternatives');
    container.replaceChildren();
    get('baseline-metrics').textContent=ok ? 'Margin $'+number(res.baseline.margin)+'/ha/year · Irrigation '+number(res.baseline.water)+' m³/ha/year' : '';
    get('profile-status').textContent=res.message || '';
    get('comparison-panel').hidden=false;
    get('baseline-name').textContent=ok?nameOf(res.baseline.rotation)+' · '+tillNames[res.baseline.tillage]+' · '+coverNames[res.baseline.cover]+' · '+(res.baseline.irrigated?'Irrigated':'Rainfed'):'';
    get('comparison-summary').textContent= ok
      ? res.rankingNote
      : res.message;
    get('comparison-note').textContent = ok
      ? (res.approximate ? 'You entered '+number(res.enteredWater)+' m³/ha/year. The closest simulated irrigation policy uses '+number(res.baseline.water)+' m³/ha/year. Changes are relative to that policy.' : 'Each change is measured against your current modeled plan.')
      : 'Use the Iowa example to explore the published simulations.';
    if(ok) {
      if (!res.alternatives.length) container.append(elt('p','No tested alternative has a value for this priority with the selected equipment. Try another priority.','empty-state'));
      for(const a of res.alternatives)container.append(card(res.baseline,a,res.priorityMetric));
      if(res.hidden && res.hidden.length){
        const why=[...new Set(res.hidden.flatMap(h=>h.reasons))].slice(0,3);
        container.append(elt('p',res.hidden.length+' simulated plans are hidden by your answers: '+why.join('; ')+'.','hidden-note'));
      }
    } else {
      const b=elt('button','Use the Iowa example','example-button'); b.type='button';
      b.addEventListener('click',()=>{defaults();show(true)});container.append(b);
    }
    if(focus) {
      get('comparison-panel').setAttribute('tabindex','-1');
      get('comparison-panel').focus({preventScroll:true});
      get('comparison-panel').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});
    }
  }
  form.addEventListener('submit',e=>{e.preventDefault();show(true)});
  form.addEventListener('input',()=>{LivePlanner.cancel();get('comparison-panel').hidden=true;get('profile-status').textContent='Select Compare to apply your changes.'});
  get('reset').addEventListener('click',()=>{defaults();show()});
  rotation.addEventListener('change',renderMarkets);
  get('site-choice').addEventListener('change',()=>{
    const pilot=get('site-choice').value==='pilot'; get('coordinate-fields').hidden=pilot;
    get('latitude').value=pilot?data.site.latitude:''; get('longitude').value=pilot?data.site.longitude:'';
    liveControls(!pilot); renderPrediction(pilot); if(!pilot){get('priority').value='water';get('live-month').value='5';get('latitude').focus();}
  });
  get('latitude').addEventListener('change',()=>{get('live-month').value=Number(get('latitude').value)<0?'11':'5'});
  let lastUnit='mm';
  get('water-unit').addEventListener('change',()=>{
    const input=get('water'), next=get('water-unit').value;
    if(input.value!=='' && lastUnit!==next) input.value=Number((Number(input.value)*(next==='mm'?0.1:10)).toFixed(6));
    lastUnit=next;
  });
  form.addEventListener('reset',()=>{lastUnit='mm'});
  defaults(); show();
})();
