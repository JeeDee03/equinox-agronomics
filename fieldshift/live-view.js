/* Live farmer interactions; one request generation owns all DOM updates. */
const LivePlanner = (() => {
  const $=id=>document.getElementById(id);
  const n=(v,d=0)=>Number.isFinite(v)?v.toLocaleString('en-US',{maximumFractionDigits:d}):'—';
  const crop=k=>k==='maize'?'Corn':k.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
  const title=s=>s.map(crop).join(' → ');
  const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e};
  let controller=null;
  function cancel(){if(controller)controller.abort();controller=null;}
  const mapping={water:'water',water_return:'roi',soil:'uncovered',climate:'worst',margin:'margin'};
  const fields={water:['Simulated irrigation','m³/ha/season',0],deficit:['Unmet crop water demand','mm/season',0],
    uncovered:['Rain on low-cover days','mm/year',0],worst:['Worst-season water-limited yield index','% of potential',1],
    frost:['Frost exposure','days/season',1],margin:['Scenario margin','local currency/ha/season',0],roi:['Additional margin per unit of water','local currency/m³',2]};
  function table(base,v){
    const tab=el('table',null,'metrics'), header=tab.createTHead().insertRow();
    for(const col of ['Measure','Current','Option','Change'])header.append(el('th',col));
    for(const [k,[name,unit,d]] of Object.entries(fields)){
      if(['margin','roi'].includes(k)&&!Number.isFinite(base[k])&&!Number.isFinite(v[k]))continue;
      const row=tab.insertRow(),label=el('th',name);label.append(el('small',unit));row.append(label);
      const mult=k==='worst'?100:1,b=base[k],a=v[k],delta=Number.isFinite(a)&&Number.isFinite(b)?(a-b)*mult:NaN;
      row.append(el('td',n(Number.isFinite(b)?b*mult:null,d)),el('td',n(Number.isFinite(a)?a*mult:null,d)),el('td',(delta>0?'+':'')+n(delta,d)));
    }
    return tab;
  }
  function readOptions(profile){
    const market={};
    for(const k of Object.keys(LiveSite.crops)){
      const group=[...document.querySelectorAll('[data-crop="'+k+'"]')], vals=group.map(e=>e.value.trim()===''?NaN:Number(e.value));
      if(vals.every(Number.isFinite))market[k]={yield:vals[0],price:vals[1],cost:vals[2]};
    }
    const waterCost=$('live-water-cost').value.trim()===''?null:Number($('live-water-cost').value);
    return {month:Number($('live-month').value),capacity:Number($('live-storage').value),budget:Number(profile.water)/(profile.unit==='mm'?1:10),
      market,waterCost,trialBudget:$('trial-budget').value.trim()===''?null:Number($('trial-budget').value),cover:profile.cover,access:profile.access};
  }
  function outcome(seq,w,opt) {
    const s=LiveSite.simulate(seq,w,opt);if(!s)return null;
    if(opt.waterCost==null&&s.water>0)s.margin=null;
    s.roi=null;
    if(s.water>0&&Number.isFinite(s.margin)){
      const rf=LiveSite.simulate(seq,w,{...opt,budget:0});if(Number.isFinite(rf.margin))s.roi=(s.margin-rf.margin)/s.water;
    }
    return s;
  }
  function section(w,seq,options,rotations,priority,label,selected=null){
    const base=outcome(seq,w,options), box=el('div');if(!base){box.append(el('p','Your selected crop calendars overlap. Choose another rotation or adjust the planting month.'));return {box,selected:[]};}
    const key=mapping[priority], low=['water','soil'].includes(priority);
    const priceReady=seq.every(k=>options.market[k]) && options.waterCost!==null;
    const useKey=(Number.isFinite(base[key])||(key==='roi'&&priceReady))?key:'deficit';
    const budgets=options.access==='no'?[0]:[...new Set([options.budget,0,options.trialBudget].filter(Number.isFinite))];
    let alternatives=[];
    if(selected){
      for(const {sequence,budget} of selected){
        const s=outcome(sequence,w,{...options,budget});
        if(s)alternatives.push({...s,budget});
      }
    }else{
      for(const rotation of rotations)for(const budget of budgets){
        if(rotation.join('|')===seq.join('|') && budget===options.budget)continue;
        const s=outcome(rotation,w,{...options,budget});
        if(s&&Number.isFinite(s[useKey])&&(useKey!=='water'||s.worst>=base.worst-1e-8))alternatives.push({...s,budget});
      }
      alternatives.sort((a,b)=>(low||useKey==='deficit'?1:-1)*(a[useKey]-b[useKey])||a.deficit-b.deficit||a.water-b.water);
      alternatives=alternatives.slice(0,3);
    }
    box.append(el('h3',label+' · '+w.first+'–'+w.last));
    box.append(el('p',selected?'The same plans and irrigation budgets, in historical order. Each change uses the current rotation under this future climate as its baseline.':useKey===key?(key==='water'?'Lower irrigation first, among plans matching or exceeding the current worst-season water-limited yield index.':'Ordered by '+fields[key][0].toLowerCase()+'.'):'Local crop budgets are needed for that financial comparison. Showing water-demand comparisons instead.','plan-footnote'));
    if(!alternatives.length)box.append(el('p','No comparable alternative with this metric and the available crop inputs.'));
    for(const s of alternatives){
      const art=el('article',null,'plan-card');art.append(el('h3',title(s.sequence)),el('p',s.budget===0?'Rainfed':'Irrigation budget: '+n(s.budget)+' mm/season','plan-meta'),table(base,s));box.append(art);
    }
    return {box,selected:alternatives};
  }
  function setup(){
    const rows=$('live-market');
    for(const k of Object.keys(LiveSite.crops)){
      const row=el('div',null,'market-row'); row.append(el('span',crop(k)));
      for(const caption of ['Potential yield (t/ha)','Price per tonne','Operating cost per ha']){
        const input=el('input');input.dataset.crop=k;input.type='number';input.step='any';input.min='0';input.setAttribute('aria-label',crop(k)+' '+caption);input.placeholder='—';row.append(input);
      }
      rows.append(row);
    }
  }
  async function show(profile,data,focus){
    cancel();const owner=new AbortController();controller=owner;const sig=owner.signal,lat=Number(profile.latitude),lon=Number(profile.longitude);
    const out=$('alternatives');out.replaceChildren();$('baseline-metrics').textContent='';$('baseline-name').textContent='';
    $('comparison-panel').hidden=false;$('comparison-summary').textContent='Loading daily NASA POWER weather for your field…';
    $('comparison-note').textContent='';$('profile-status').textContent='Loading local data…';
    if(focus)$('comparison-panel').scrollIntoView({block:'start'});
    try{
      if(!profile.rotation.every(k=>Object.hasOwn(LiveSite.crops,k)))throw Error('Select a rotation containing supported crops.');
      const opt=readOptions(profile);
      const soilFlag=$('live-soil-auto').checked;
      const [w,carbon,capacity]=await Promise.all([LiveSite.history(lat,lon,sig),LiveSite.soilCarbon(lat,lon,sig).catch(()=>null),
        soilFlag?LiveSite.storageCapacity(lat,lon,sig).catch(()=>null):null]);
      if(sig.aborted)return;
      if(capacity!=null)opt.capacity=capacity;
      $('profile-status').textContent='NASA weather loaded for '+lat+'°, '+lon+'°.';
      $('comparison-summary').textContent='Local rotation screening · '+lat+'°, '+lon+'°. All options share this site’s weather and your management assumptions.';
      $('baseline-name').textContent=title(profile.rotation);
      $('baseline-metrics').textContent='Annual irrigation budget '+n(opt.budget)+' mm · '+(profile.tillage.replaceAll('_',' '))+' · '+profile.cover.replaceAll('_',' ');
      $('comparison-note').textContent='NASA root-zone wetness '+n(w.wet,2)+' (0–1). '+(carbon?'SoilGrids starting carbon stock '+n(carbon.stock)+' t C/ha in the top 30 cm. ':'SoilGrids carbon stock unavailable. ')+(capacity!=null?'SoilGrids 0–1 m available water: ':'Scenario root-zone storage: ')+n(opt.capacity)+' mm.';
      const base=LiveSite.simulate(profile.rotation,w,opt);
      if(base)$('comparison-note').textContent+=' Mean annual NASA rainfall: '+n(base.rain)+' mm.';
      // Candidate rotations for this location: rotation library on local climate normals.
      let rotations=data.rotations;
      if(typeof RotationLibrary!=='undefined'&&data.library&&profile.answers){
        const lib=RotationLibrary.create(data.library.crops,data.library.strategies);
        const normals=RotationLibrary.climateNormals(w.days);
        const built=lib.build(Object.assign({},profile.answers,{current:{cycle:profile.rotation,cover:profile.cover,tillage:profile.tillage,irrigation_alpha:1}}),normals,{main:null});
        const seen=new Set();rotations=[];
        for(const c of built.candidates){const k=c.cycle.join('|');if(c.eligible&&!seen.has(k)&&c.cycle.every(x=>Object.hasOwn(LiveSite.crops,x))){seen.add(k);rotations.push(c.cycle);}}
        const box=$('prediction');box.hidden=false;
        $('prediction-text').textContent='NASA POWER climate '+normals.years.join('–')+': '+n(normals.annual_precip_mm)+' mm rain a year; warmest month '+n(Math.max(...normals.tavg_c),1)+' °C, coldest '+n(Math.min(...normals.tavg_c),1)+' °C.';
        const pool=$('crop-pool');pool.replaceChildren();
        for(const r of built.crop_pool.main?Object.values(built.crop_pool.main):[]){const li=el('li',(LiveSite.crops[r.crop]?.name||r.crop.replaceAll('_',' '))+(r.status==='suitable'?' ✓':r.status==='marginal'?' ~':''));li.className=r.status;li.title=r.reasons.join(' ')||'Fits the local temperature and rainfall';pool.append(li);}
        if(!rotations.length)rotations=data.rotations;
      }
      const past=section(w,profile.rotation,opt,rotations,profile.priority,'Historical weather');
      out.append(past.box);
      const source=el('a','Inspect the NASA series for this point');source.href=w.url;source.target='_blank';source.rel='noopener';out.append(source);
      if(!past.selected.length)return;
      const button=el('button','Compare under future climate','example-button'), futureBox=el('div');button.type='button';out.append(button,futureBox);
      button.onclick=async()=>{
        button.disabled=true;futureBox.textContent='Loading NASA GFDL-ESM4, SSP2-4.5…';
        try{
          const f=await LiveSite.future(lat,lon,sig,(i,total)=>{if(!sig.aborted)futureBox.textContent='Loading projection · '+i+' / '+total+' files';});
          if(sig.aborted)return;
          futureBox.replaceChildren(section(f,profile.rotation,opt,rotations,profile.priority,'GFDL-ESM4 · SSP2-4.5',past.selected).box);
          const a=el('a','NASA projection source');a.href=f.url;a.target='_blank';a.rel='noopener';futureBox.append(a);
          button.hidden=true;
        }catch(e){if(!sig.aborted){futureBox.textContent='Projection unavailable. '+e.message+' Historical results remain available.';button.disabled=false;}}
      };
    }catch(e){
      if(sig.aborted)return;
      $('profile-status').textContent='Local assessment unavailable.';$('comparison-summary').textContent=e.message;
      $('comparison-note').textContent='Check the field coordinates and internet connection, then select Compare plans to retry.';
    }
  }
  return {setup,cancel,show};
})();
