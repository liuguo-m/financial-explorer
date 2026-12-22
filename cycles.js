'use strict';
const pages={
 all:['总览',''],metal:['金属','gold silver copper aluminum platinum palladium rhodium iridium ruthenium'],
 steel:['钢铁','steel_rebar steel_hot_rolled steel_coke'],coal:['煤炭','coking_coal thermal_coal_q5500 thermal_coal_nbs australian_coal_plv australian_coal_hcc'],
 pig:['生猪','hog hog_crossbred hog_crossbred_nbs','P'],glass:['浮法玻璃','','G'],soda:['纯碱','','A'],
 paper:['造纸','','T'],solar:['光伏','','S'],cement:['水泥','','C'],milk:['原奶','','D'],liquor:['白酒','','W'],
 oil:['原油','crude_oil'],farm:['农产品','molasses corn_starch']
};
let page='all',cycleData=null,steelStarted=false;
const groupOf=id=>Object.keys(pages).find(k=>pages[k][1].split(' ').includes(id))||'all';
const stocksFor=k=>commodityState.items.filter(x=>k==='all'||groupOf(x.id)===k);
const rankClass=n=>!Number.isFinite(n)?'':n<=10?'low-rank':n>=90?'high-rank':'';
const rankLabel=n=>rankClass(n)==='low-rank'?'低位':rankClass(n)==='high-rank'?'高位':'';
const ageDays=d=>(Date.now()-Date.parse(d+'T00:00:00+08:00'))/86400000;
function median(a){
 if(!a.length)return null;
 a.sort((x,y)=>x-y);
 return (a[Math.floor((a.length-1)/2)]+a[Math.floor(a.length/2)])/2;
}
function seriesRank(series,y){
 const rows=Object.entries(series.rows).sort(),last=rows.at(-1),end=new Date(last[0]);
 const freq=series.freq,maxGap={周:22,月:65,旬:25,季:100}[freq];
 if(!maxGap||ageDays(last[0])>({周:21,旬:32,月:65,季:155}[freq]))return null;
 end.setUTCFullYear(end.getUTCFullYear()-Number(y));
 const cutoff=end.toISOString().slice(0,10),windowRows=rows.filter(([day])=>day>=cutoff);
 if(rows[0][0]>cutoff||windowRows.length<y*({周:40,月:10,季:4,旬:30}[freq]))return null;
 if(windowRows.some(([day],i)=>i&&(Date.parse(day)-Date.parse(windowRows[i-1][0]))/86400000>maxGap))return null;
 const price=last[1].value;
 return windowRows.reduce((s,[,r])=>s+(r.value<price?1:r.value===price ? 0.5 : 0),0)*100/windowRows.length;
}
function cycleTabs(){
 const bar=el('sectorTabs'),y=el('rankPeriod').value;
 bar.replaceChildren();
 for(const [k,[label,,prefix]] of Object.entries(pages)){
  const group=stocksFor(k),ranks=group.map(x=>x.stale||x.error?null:x.windows?.[y]?.percentile).filter(Number.isFinite);
  const n=k==='all'?null:median(ranks);
  const b=node('button',label,rankClass(n));b.type='button';b.setAttribute('aria-pressed',String(k===page));
  if(n!==null)b.append(node('small',(rankLabel(n)||'')+fmt(n,1)+'% · '+ranks.length+'/'+group.length));
  else b.append(node('small',k==='all'?group.length+' 个品种':prefix?'3 组指标':'分位不足'));
  b.onclick=()=>goSector(k);bar.append(b);
 }
}
function goSector(k,preferred){
 if(!pages[k])k='all';
 if(location.hash!=='#'+k)history.pushState(null,'','#'+k);
 showSector(k,preferred);
}
function openSector(){
 let k=location.hash.slice(1);
 if(k==='steel-fundamentals')k='steel';
 showSector(pages[k]&&Object.hasOwn(pages,k)?k:'all');
}
function showSector(k,preferred){
 page=k;cycleTabs();
 const [label,,prefix]=pages[k],group=stocksFor(k);
 el('searchCommodity').value='';el('onlyAttention').checked=false;
 document.querySelector('.commodity-list h2').textContent=k==='all'?'品种概览':label+'行情';
 for(const cls of ['.commodity-list','.commodity-detail'])document.querySelector(cls).hidden=!group.length;
 el('steel-fundamentals').hidden=k!=='steel';
 if(k==='steel'&&!steelStarted){
  steelStarted=true;loadSteelIndicators().catch(()=>{el('steel-status').textContent='钢铁指标暂不可用';steelStarted=false;});
 }
 el('cyclePanel').hidden=!prefix;
 if(prefix)showCycle(prefix,label);
 if(group.length)select(preferred||group.find(x=>x.attention)?.id||group[0].id);
 else{commodityState.selected=null;commodityState.request++;}
}
function spark(rows){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox','0 0 115 32');svg.setAttribute('width','115');svg.setAttribute('height','32');
 const vals=rows.map(([,r])=>r.value),hi=Math.max(...vals),lo=Math.min(...vals);
 const line=document.createElementNS(ns,'polyline');
 line.setAttribute('points',vals.map((v,i)=>[2+111*i/(vals.length-1),hi===lo?16:29-26*(v-lo)/(hi-lo)].join(',')).join(' '));
 line.setAttribute('stroke','#237487');line.setAttribute('stroke-width',2);line.setAttribute('fill','none');svg.append(line);return svg;
}
function showCycle(prefix,label){
 const panel=el('cyclePanel');panel.replaceChildren(node('h2',label+' · 周期指标'));
 if(!cycleData){panel.append(node('p','指标数据暂不可用'));return;}
 const y=el('rankPeriod').value,checks=cycleData.checks;
 const auto={C01:'C-A',C02:'C-A',C03:'C-A',S03:'S-D',D02:'D-B'};
 panel.append(node('p','点击指标查看逐期数值与原文。趋势按观测顺序排列，分位仅比较同一序列。库存高低不代表盈利好坏。','muted'));
 const wrap=node('div','','commodity-table'),table=node('table'),head=table.createTHead().insertRow();
 for(const t of ['指标 / 口径','最新值','统计期','上期记录','变化','走势',y+' 年分位','数据来源'])head.append(node('th',t));
 const body=table.createTBody();wrap.append(table);panel.append(wrap);
 for(const [key,[,title]] of Object.entries(cycleData.metrics)){
  if(key[0]!==prefix)continue;
  const check=checks[auto[key]],companies=Object.keys(checks).filter(x=>/^\d{6}$/.test(x));
  const status=check?(check.error?'自动检查失败 · 保留历史':'自动检查'):/^W0[23]$/.test(key)?(companies.some(c=>checks[c].error)?'部分公司检查失败':'自动检查'):'报告样例';
  const heading=body.insertRow().insertCell();heading.colSpan=8;heading.className='cycleHeading';
  heading.textContent=key+'　'+title+'　·　'+status;
  for(const [name,s] of Object.entries(cycleData.series)){
   if(!name.startsWith(key+' '))continue;
   const rows=Object.entries(s.rows).sort(),[d,r]=rows.at(-1),prev=rows.at(-2),tr=body.insertRow();
   const b=node('button',name.slice(4));tr.insertCell().append(b);
   const stale=ageDays(d)>({周:21,旬:32,月:65,季:155}[s.freq]);
   tr.insertCell().textContent=fmt(r.value)+' '+s.unit;
   tr.insertCell().textContent=d+(stale?' · 过期':'');
   const old=tr.insertCell();old.textContent=prev?fmt(prev[1].value):'—';if(prev)old.append(node('small',prev[0]));
   const delta=prev?r.value-prev[1].value:null;
   tr.insertCell().textContent=prev?(delta>0?'+':'')+fmt(delta)+(s.unit==='%'?' 个百分点':''):'—';
   tr.insertCell().append(rows.length>=3?spark(rows):node('small',rows.length+' 期'));
   const n=seriesRank(s,y),cell=tr.insertCell();cell.className=rankClass(n);
   cell.textContent=n===null?'—':rankLabel(n)+' '+fmt(n,1)+'%';
   const a=link(s.source,r.url);a.target='_blank';a.rel='noopener';tr.insertCell().append(a);
   const historyRow=body.insertRow();historyRow.hidden=true;
   const part=historyRow.insertCell();part.colSpan=8;
   part.append(node('p',s.freq+'度 · '+rows.length+' 期 · '+(r.note||title)));
   for(const [day,point] of rows.reverse()){
    const l=link(day+'　'+fmt(point.value)+' '+s.unit,point.url);l.target='_blank';l.rel='noopener';part.append(l,'　');
   }
   b.onclick=()=>{historyRow.hidden=!historyRow.hidden;};
  }
 }
 const details=node('details');details.append(node('summary','查看来源核查结果与原文入口'));
 const used=new Set(Object.entries(cycleData.metrics).filter(([id])=>id[0]===prefix).flatMap(([,m])=>m[2].split('、')));
 if(prefix==='W')used.add('W-C');
 for(const [key,[name,url,note]] of Object.entries(cycleData.links)){
  if(!used.has(key.slice(0,3)))continue;
  const p=node('p'),a=link(key+' · '+name,url);a.target='_blank';a.rel='noopener';p.append(a,'　'+note);details.append(p);
 }
 for(const [id,info] of Object.entries(checks))if(used.has(id)||(prefix==='W'&&/^\d{6}$/.test(id))){
  details.append(node('p',id+' 最近检查 '+info.checked.slice(0,16).replace('T',' ')+(info.error?' · '+info.error+'，上次成功 '+(info.ok||'暂无'):' · 正常')));
 }
 panel.append(details);
}
window.addEventListener('hashchange',openSector);
document.getElementById('rankPeriod').onchange=()=>{cycleTabs();if(pages[page][2])showCycle(pages[page][2],pages[page][0]);};
