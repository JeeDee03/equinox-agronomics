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
  }
  function values() {
    return {latitude:get('latitude').value,longitude:get('longitude').value,
      rotation:rotation.value.split('|'), tillage:get('tillage').value,cover:get('cover').value,
      water:get('water').value,unit:get('water-unit').value,access:get('irrigation-access').value,priority:get('priority').value};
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
  get('site-choice').addEventListener('change',()=>{
    const pilot=get('site-choice').value==='pilot'; get('coordinate-fields').hidden=pilot;
    get('latitude').value=pilot?data.site.latitude:''; get('longitude').value=pilot?data.site.longitude:'';
    liveControls(!pilot); if(!pilot){get('priority').value='water';get('live-month').value='5';get('latitude').focus();}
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
