/* Coordinate-specific public data and a daily screening model. No Iowa outputs enter these calculations. */
const LiveSite = (() => {
  const day = 86400000, rad = Math.PI / 180;
  // FAO-56 single-coefficient planning profiles, representative stage lengths and FAO yield-response scenarios.
  // Each entry gives stage lengths, initial/middle/end Kc, seasonal Ky and planting offset in days.
  const crops = {
    maize:[[25,40,45,30],[.30,1.20,.35],1.25,0], soybean:[[20,30,60,25],[.40,1.15,.50],.85,10],
    sorghum:[[20,35,40,30],[.30,1.05,.55],.9,5], sunflower:[[25,35,45,25],[.35,1.15,.35],.95,0],
    oats:[[15,25,50,30],[.30,1.15,.25],1.05,-25], winter_wheat:[[60,100,65,30],[.40,1.15,.30],1.05,165],
    alfalfa:[[25,40,230,70],[.4,.95,.6],1.1,0]
  };
  const dateKey = t=>new Date(t).toISOString().slice(0,10).replaceAll('-','');
  const mean = a=>a.reduce((s,x)=>s+x,0)/a.length;
  const finite = Number.isFinite;
  const cache = new Map();
  async function download(url,kind,signal) {
    if(cache.has(url))return cache.get(url);
    const response=await fetch(url,{signal:AbortSignal.any([signal,AbortSignal.timeout(50000)])});
    if(!response.ok)throw Error('Data service returned HTTP '+response.status);
    const value=await response[kind]();
    if(cache.size>=100)cache.delete(cache.keys().next().value);
    cache.set(url,value); return value;
  }
  function et0(lat,t,low,high) {
    const n=(t-Date.UTC(new Date(t).getUTCFullYear(),0,1))/day+1, angle=2*Math.PI*n/365;
    const decl=.409*Math.sin(angle-1.39), phi=lat*rad;
    const sunset=Math.acos(Math.max(-1,Math.min(1,-Math.tan(phi)*Math.tan(decl))));
    const ra=24*60/Math.PI*.082*(1+.033*Math.cos(angle))*(sunset*Math.sin(phi)*Math.sin(decl)+Math.cos(phi)*Math.cos(decl)*Math.sin(sunset));
    return Math.max(0,.0023*((high+low)/2+17.8)*Math.sqrt(high-low)*.408*ra);
  }
  function powerUrl(lat,lon,first,last) {
    return 'https://power.larc.nasa.gov/api/temporal/daily/point?'+new URLSearchParams({latitude:lat,longitude:lon,start:first+'0101',end:last+'1231',community:'AG',parameters:'T2M_MAX,T2M_MIN,PRECTOTCORR,GWETROOT',format:'JSON','time-standard':'LST'});
  }
  function powerDays(obj,lat,lon,first,last) {
    const p=obj.properties?.parameter, coords=obj.geometry?.coordinates, units=obj.parameters;
    if(!coords || Math.abs(coords[0]-lon)>.02 || Math.abs(coords[1]-lat)>.02 || units?.T2M_MIN?.units!=='C' || units?.T2M_MAX?.units!=='C' || units?.PRECTOTCORR?.units!=='mm/day')throw Error('Unexpected NASA point or units.');
    const out=[],wet=[];
    for(let t=Date.UTC(first,0,1);t<Date.UTC(last+1,0,1);t+=day){
      const k=dateKey(t),low=p.T2M_MIN[k],high=p.T2M_MAX[k],rain=p.PRECTOTCORR[k],w=p.GWETROOT?.[k];
      if(![low,high,rain].every(finite)||low< -95||high>65||high<low||rain<0)throw Error('NASA has missing or invalid weather on '+k+'.');
      if(finite(w)&&w>=0&&w<=1)wet.push(w);
      out.push({t,low,high,rain,et:et0(lat,t,low,high)});
    }
    if(wet.length<out.length*.9)throw Error('No reliable NASA land/root-zone coverage at these coordinates. Check that the point is on land.');
    return {days:out,wet:mean(wet)};
  }
  async function history(lat,lon,signal) {
    let last=new Date().getUTCFullYear()-1,first=last-11;
    let url=powerUrl(lat,lon,first-2,last), obj=await download(url,'json',signal);
    // At the beginning of January, the final weather days can still be unpublished.
    const recent=obj.properties?.parameter?.T2M_MAX, recentDay=recent?.[last+'1231'];
    if(new Date().getUTCMonth()===0 && recent && (!finite(recentDay)||recentDay< -95)){
      first--;last--;url=powerUrl(lat,lon,first-2,last);obj=await download(url,'json',signal);
    }
    return {...powerDays(obj,lat,lon,first-2,last),first,last,url};
  }
  // Decode the first signed pixel of the one-cell WCS GeoTIFF, including tiled DEFLATE.
  async function soilPixel(lat,lon,property,depth,signal) {
    const d=.0005, url='https://maps.isric.org/mapserv?'+new URLSearchParams({map:'/map/'+property+'.map',SERVICE:'WCS',VERSION:'1.0.0',REQUEST:'GetCoverage',COVERAGE:property+'_'+depth+'_mean',CRS:'EPSG:4326',BBOX:[lon-d,lat-d,lon+d,lat+d].join(','),WIDTH:1,HEIGHT:1,FORMAT:'GEOTIFF_INT16'});
    const raw=await download(url,'arrayBuffer',signal), v=new DataView(raw), le=v.getUint16(0)===0x4949;
    if(v.getUint16(2,le)!==42)throw Error('Invalid soil tile.');
    const ptr=v.getUint32(4,le), n=v.getUint16(ptr,le), tags={};
    for(let i=0;i<n;i++){const q=ptr+2+12*i, tag=v.getUint16(q,le);tags[tag]=v.getUint16(q+2,le)===3?v.getUint16(q+8,le):v.getUint32(q+8,le);}
    if(tags[256]!==1||tags[257]!==1||tags[258]!==16||tags[339]!==2)throw Error('Unexpected soil raster type.');
    const start=tags[324]??tags[273], size=tags[325]??tags[279];
    let buf=raw.slice(start,start+size);
    if(tags[259]===8)buf=await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer();
    else if(tags[259]!==1)throw Error('Unknown soil raster compression.');
    const stock=new DataView(buf).getInt16(0,le);
    if(stock<=0||stock>2000)throw Error('No soil stock at this point.');
    return {stock,url};
  }
  const soilCarbon=(lat,lon,signal)=>soilPixel(lat,lon,'ocs','0-30cm',signal);
  async function storageCapacity(lat,lon,signal) {
    let capacity=0;
    for(const [layer,thickness] of [['0-5cm',.05],['5-15cm',.10],['15-30cm',.15],['30-60cm',.30],['60-100cm',.40]]) {
      const [fc,wp]=await Promise.all(['wv0033','wv1500'].map(p=>soilPixel(lat,lon,p,layer,signal)));
      if(fc.stock<=wp.stock||fc.stock>1000)throw Error('Invalid soil water retention layer.');
      capacity+=(fc.stock-wp.stock)*thickness;
    }
    return capacity;
  }
  // GFDL-ESM4 has a native 365-day calendar. Read the original point subset in SI units.
  async function future(lat,lon,signal,progress) {
    const first=2041,last=2044, tasks=[], records=new Map(), links=[];
    for(let y=first-2;y<=last;y++)for(const variable of ['pr','tasmin','tasmax'])tasks.push([y,variable]);
    let done=0, next=0;
    async function worker(){
      while(next<tasks.length){
        const [y,k]=tasks[next++], folder='https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/';
        const url=folder+k+'/'+k+'_day_GFDL-ESM4_ssp245_r1i1p1f1_gr1_'+y+'_v2.0.nc?'+new URLSearchParams({var:k,latitude:lat,longitude:lon,time_start:y+'-01-01T00:00:00Z',time_end:y+'-12-31T23:59:59Z',accept:'csv'});
        const rows=(await download(url,'text',signal)).trim().split(/\r?\n/);
        const unit=k==='pr'?'kg m-2 s-1':'K';
        if(!rows.shift().includes(k+'[unit="'+unit+'"]')||rows.length!==365)throw Error('Incomplete NASA projection or unexpected units.');
        for(const row of rows){
          const [stamp,,clat,clon,value]=row.split(','),t=Date.parse(stamp.slice(0,10)+'T00:00:00Z'), x=Number(value);
          if(!finite(t)||stamp.slice(0,4)!==String(y)||[clat,clon,value].some(v=>!v?.trim()||!finite(Number(v)))||Math.abs(Number(clat)-lat)>.26||Math.abs(((Number(clon)-lon+540)%360)-180)>.26||(k==='pr'?(x<0||x>.05):(x<160||x>350)))throw Error('Projection cell or value outside supported bounds.');
          if(!records.has(t))records.set(t,{t});
          const rec=records.get(t);if(k in rec)throw Error('Duplicate projected day.');rec[k]=x;
        }
        links.push(url);progress(++done,tasks.length);
      }
    }
    await Promise.all([worker(),worker(),worker()]);
    const days=[];
    for(let t=Date.UTC(first-2,0,1);t<Date.UTC(last+1,0,1);t+=day){
      if(dateKey(t).slice(4)==='0229')continue;
      const r=records.get(t);if(!r||![r.pr,r.tasmin,r.tasmax].every(finite)||r.tasmin>r.tasmax)throw Error('Unmatched projected dates.');
      const low=r.tasmin-273.15,high=r.tasmax-273.15;days.push({t,low,high,rain:r.pr*86400,et:et0(lat,t,low,high)});
    }
    return {first,last,days,url:links.sort()[0]};
  }
  function calendar(crop,harvestYear,month){
    const [stages,,,offset]=crops[crop], length=stages.reduce((a,b)=>a+b),startDate=y=>Date.UTC(y,month-1,1)+offset*day;
    let start=startDate(harvestYear);
    while(new Date(start+(length-1)*day).getUTCFullYear()>harvestYear)start=startDate(new Date(start-offset*day).getUTCFullYear()-1);
    return {crop,start,end:start+(length-1)*day,length,stages};
  }
  function simulate(sequence,weather,opt){
    const {days,first,last}=weather;const seasons=[];
    for(let y=first-1;y<=last+1;y++){
      const index=((y-first)%sequence.length+sequence.length)%sequence.length;
      const s=calendar(sequence[index],y,opt.month);
      if(seasons.length && seasons.at(-1).end>=s.start)return null;
      seasons.push({...s,y, demand:0,actual:0,irrigation:0,frost:0});
    }
    let storage=opt.capacity*.5, bareRain=0,rain=0,idx=0;
    for(const w of days){
      while(idx<seasons.length && w.t>seasons[idx].end)idx++;
      const s=seasons[idx],active=s && w.t>=s.start;
      const reporting=new Date(w.t).getUTCFullYear()>=first;
      const gap=(!active&&idx>0)?(w.t-seasons[idx-1].end)/day:0;
      const rye=!active&&opt.cover!=='none'&&gap>14&&(!s||s.start-w.t>10*day);
      let kc=rye?.65:.25,protectedSurface=rye;
      if(active){
        const [a,b,c,d]=s.stages, age=(w.t-s.start)/day, [ki,km,ke]=crops[s.crop][1];
        kc=age<a?ki:age<a+b?ki+(km-ki)*(age-a)/b:age<a+b+c?km:km+(ke-km)*(age-a-b-c)/d;
        protectedSurface=age>=a;
      }
      if(reporting){rain+=w.rain;if(!protectedSurface)bareRain+=w.rain;}
      storage=Math.min(opt.capacity,storage+w.rain);
      const demand=kc*w.et;
      if(active&&storage<opt.capacity*.5 && demand>0){
        const amount=Math.max(0,Math.min(8,opt.budget-s.irrigation,opt.capacity-storage));storage+=amount;s.irrigation+=amount;
      }
      const actual=Math.min(demand,storage);storage-=actual;
      if(active){s.demand+=demand;s.actual+=actual;if(w.low<0)s.frost++;}
    }
    const years=seasons.filter(s=>s.y>=first && s.y<=last);
    const ratios=years.map(s=>Math.max(0,1-crops[s.crop][2]*(1-s.actual/Math.max(.001,s.demand))));
    const margins=years.map((s,i)=>{const e=opt.market[s.crop];return e?e.yield*ratios[i]*e.price-e.cost-s.irrigation*10*opt.waterCost:null});
    return {sequence,water:mean(years.map(s=>s.irrigation))*10,deficit:mean(years.map(s=>s.demand-s.actual)),
      relative:mean(ratios),worst:Math.min(...ratios),uncovered:bareRain/years.length,rain:rain/years.length,
      frost:mean(years.map(s=>s.frost)),margin:margins.every(finite)?mean(margins):null};
  }
  return {history,soilCarbon,storageCapacity,future,simulate,powerDays,crops};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=LiveSite;
