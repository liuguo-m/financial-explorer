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
const sampling={
 日:[12,12,200],周:[21,23,40],旬:[32,32,30],半月:[40,40,19],月:[65,65,10],季:[155,100,4],
 '月（3–12月）':[65,65,10]
};
function seriesStale(s,day){
 // January and February are not published separately in the industrial output tables.
 return ageDays(day)>(s.freq==='月（3–12月）'&&day.endsWith('-12-31')?120:sampling[s.freq][0]);
}
function since(day,y){
 const end=new Date(day);
 end.setUTCFullYear(end.getUTCFullYear()-Number(y));
 return end.toISOString().slice(0,10);
}
function seriesRank(series,y){
 const rows=Object.entries(series.rows).sort(),last=rows.at(-1);
 const rule=sampling[series.freq];
 if(!last||!rule||seriesStale(series,last[0]))return null;
 const cutoff=since(last[0],y),windowRows=rows.filter(([day])=>day>=cutoff);
 if(rows[0][0]>cutoff||windowRows.length<y*rule[2])return null;
 if(windowRows.some(([day,r],i)=>{
  const prev=i?windowRows[i-1][0]:cutoff;
  const seasonal=series.freq==='月（3–12月）'&&prev.endsWith('-12-31')&&day.endsWith('-03-31');
  return !Number.isFinite(r.value)||(Date.parse(day)-Date.parse(prev))/86400000>(seasonal?91:rule[1]);
 }))return null;
 const price=last[1].value;
 return windowRows.reduce((s,[,r])=>s+(r.value<price?1:r.value===price ? 0.5 : 0),0)*100/windowRows.length;
}
function plotCycle(rows,s,box){
 const mini=!box,w=mini?108:Math.max(290,box.clientWidth),h=mini?32:228;
 const left=mini?3:75,right=w-(mini?3:12),top=mini?3:14,bottom=h-(mini?3:30);
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 svg.setAttribute('viewBox',[0,0,w,h].join(' '));svg.setAttribute('width',w);svg.setAttribute('height',h);
 function add(tag,attrs,t){
  const n=document.createElementNS(svg.namespaceURI,tag);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
  if(t!==undefined)n.textContent=t;
  svg.append(n);return n;
 }
 const times=rows.map(([d])=>Date.parse(d)),values=rows.map(([,r])=>r.value);
 const high=Math.max(...values),low=Math.min(...values);
 const x=i=>times.length===1?(left+right)/2:left+(right-left)*(times[i]-times[0])/(times.at(-1)-times[0]);
 const y=v=>high===low?(top+bottom)/2:bottom-(bottom-top)*(v-low)/(high-low);
 const gap=i=>i>0&&(times[i]-times[i-1])>sampling[s.freq][1]*86400000;
 if(!mini){
  for(let i=0;i<=(high===low?0:4);i++){
   const v=low+(high-low)*i/4;
   add('line',{x1:left,x2:right,y1:y(v),y2:y(v),stroke:'#dce6ec'});
   add('text',{x:left-6,y:y(v)+4,'text-anchor':'end',fill:'#516878'},fmt(v));
  }
  const n=Math.min(rows.length,Math.max(2,Math.floor((right-left)/114)));
  for(let i=0;i<n;i++){
   const j=Math.round(i*(rows.length-1)/Math.max(1,n-1));
   add('text',{x:x(j),y:h-7,'text-anchor':n===1?'middle':i===0?'start':i===n-1?'end':'middle',fill:'#516878'},rows[j][0]);
  }
 }
 add('path',{d:values.map((v,i)=>(!i||gap(i)?'M':'L')+x(i)+' '+y(v)).join(' '),stroke:'#087e88','stroke-width':mini?1.6:2,fill:'none'});
 values.forEach((v,i)=>{
  if((!mini&&rows.length<65)||i===rows.length-1||gap(i)||gap(i+1))
   add('circle',{cx:x(i),cy:y(v),r:mini?1.8:3,fill:'#087e88'});
 });
 if(mini)return svg;
 const cross=add('line',{y1:top,y2:bottom,stroke:'#5b7d90','stroke-dasharray':'3 3'});
 const dot=add('circle',{r:4,fill:'#12486c',stroke:'white'});
 const caption=node('div','','cycleReadout');
 let pos=rows.length-1;
 function focus(i){
  pos=i;const [d,r]=rows[i],a=link('原文',r.url);a.target='_blank';a.rel='noopener';
  for(const k of ['x1','x2'])cross.setAttribute(k,x(i));
  dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(r.value));
  caption.replaceChildren(node('strong',d+'　'+fmt(r.value)+' '+s.unit),'　',a,'　'+(r.note||''));
 }
 svg.tabIndex=0;svg.setAttribute('aria-label','左右键逐期查看数值');
 svg.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();focus(Math.max(0,Math.min(rows.length-1,pos+(e.key==='ArrowRight'?1:-1))))}};
 svg.onpointermove=svg.onpointerdown=e=>{
  const rect=svg.getBoundingClientRect(),px=(e.clientX-rect.left)*w/rect.width;
  focus(times.reduce((best,_,i)=>Math.abs(x(i)-px)<Math.abs(x(best)-px)?i:best,0));
 };
 focus(pos);box.replaceChildren(svg,caption);
}
function showChart(host,name,s){
 const rows=Object.entries(s.rows).sort(),tools=node('div','','commodity-toolbar'),chart=node('div');
 const history=node('details');history.append(node('summary','逐期数据和原文 · '+rows.length+' 期'));
 history.ontoggle=()=>{
  if(!history.open||history.children.length>1)return;
  for(const [day,r] of rows.slice().reverse()){
   const a=link(day+'　'+fmt(r.value)+' '+s.unit,r.url);a.target='_blank';a.rel='noopener';history.append(a,'　');
  }
 };
 const title=node('h2',name.slice(4)+' · '+s.source+'（'+s.unit+'）'+(rows.length===1?' · 仅 1 期，待积累':''));
 tools.append(title);
 host.replaceChildren(tools,chart,history);
 let years=0;
 function draw(){
  const cutoff=years?since(rows.at(-1)[0],years):'';
  const windowRows=rows.filter(([d])=>d>=cutoff);
  plotCycle(windowRows,s,chart);
  for(const b of tools.querySelectorAll('button'))b.setAttribute('aria-pressed',String(+b.value===years));
 }
 for(const y of [1,5,10,0]){
  const b=node('button',y?y+' 年':'全部');b.value=y;b.onclick=()=>{years=y;draw()};tools.append(b);
 }
 draw();
 host.redraw=draw;
}
function cycleTabs(){
 const bar=el('sectorTabs'),y=el('rankPeriod').value;
 bar.replaceChildren();
 for(const [k,[label,,prefix]] of Object.entries(pages)){
  const group=stocksFor(k),ranks=group.map(x=>x.stale||x.error?null:x.windows?.[y]?.percentile).filter(Number.isFinite);
  let total=group.length;
  if(prefix&&!total&&cycleData){
   const sets=Object.entries(cycleData.series).filter(([id])=>id.startsWith(prefix));
   total=sets.length;
   for(const [,series] of sets){
    const r=seriesRank(series,y);if(r!==null)ranks.push(r);
   }

  }
  const n=k==='all'?null:median(ranks);
  const b=node('button',label,rankClass(n));b.type='button';b.setAttribute('aria-pressed',String(k===page));
  b.title='同周期有效分位的中位数，库存高低不代表盈利好坏';if(n!==null)b.append(node('small',(rankLabel(n)||'')+fmt(n,1)+'% · '+ranks.length+'/'+total));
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
const cycleFeeds={
 A:['东亚期货','纯碱月产量'],C:['C-A','国家统计局'],P:['东亚期货','国信证券','天风证券','开源证券','华源证券','自繁自养利润'],
 G:['国家统计局','东亚期货','长江期货'],W:['申银万国'],D:['中信建投','华泰证券','国信证券','中银国际证券','D-B','河南省奶业协会','集贸市场转载'],
 S:['东亚期货','光伏组件产能利用率','国家统计局','S-D','光伏月产量','InfoLink'],T:['华安证券','国家统计局']
};
function showCycle(prefix,label){
 const panel=el('cyclePanel');panel.replaceChildren(node('h2',label+' · 周期指标'));
 if(!cycleData){panel.append(node('p','指标数据暂不可用'));return;}
 const checks=cycleData.checks,host=node('div','','cyclePlot');
 const entries=Object.entries(cycleData.series).filter(([key])=>key.startsWith(prefix));
 panel.append(node('p','点指标或小图切换走势，滑动或按左右键查看原值。大段缺失处断线，过期或历史不足时不计算分位。','muted'),host);
 const wrap=node('div','','commodity-table'),table=node('table'),head=table.createTHead().insertRow();
 for(const t of ['指标 / 口径','最新值','统计期','走势','1 年分位','5 年分位','10 年分位','上期记录','变化','来源'])head.append(node('th',t));
 const body=table.createTBody();wrap.append(table);panel.append(wrap);
 let active,initial,best=-1;
 for(const [key,[,title]] of Object.entries(cycleData.metrics)){
  if(key[0]!==prefix)continue;
  const heading=body.insertRow().insertCell();heading.colSpan=10;heading.className='cycleHeading';
  heading.textContent=key+'　'+title;
  for(const [name,s] of entries){
   if(!name.startsWith(key+' '))continue;
   const rows=Object.entries(s.rows).sort(),[d,r]=rows.at(-1),prev=rows.at(-2),tr=body.insertRow();
   const b=node('button',name.slice(4));tr.insertCell().append(b);
   const stale=seriesStale(s,d);
   tr.insertCell().textContent=fmt(r.value)+' '+s.unit;
   const day=tr.insertCell();day.append(d,node('small',s.freq+' · '+rows.length+'期'+(stale?' · 过期':'')));
   const graph=tr.insertCell();graph.append(plotCycle(rows,s));
   for(const y of [1,5,10]){
    const n=seriesRank(s,y),cell=tr.insertCell();cell.className=rankClass(n);
    cell.textContent=n===null?'—':rankLabel(n)+' '+fmt(n,1)+'%';
    cell.title=n===null?(stale?'数据已过期':rows[0][0]>since(d,y)?'历史不足 '+y+' 年':'样本不足或缺期过长'):'最新值的历史分位';
   }
   const old=tr.insertCell();old.textContent=prev?fmt(prev[1].value):'—';if(prev)old.append(node('small',prev[0]));
   const delta=prev?r.value-prev[1].value:null;
   tr.insertCell().textContent=prev?(delta>0?'+':'')+fmt(delta)+(s.unit==='%'?' 个百分点':''):'—';
   const a=link(s.source,r.url);a.target='_blank';a.rel='noopener';tr.insertCell().append(a);
   if(s.archive||['浙商期货','万联证券'].includes(s.source)||/4.8[-/]5mm|漂白化学浆|高强|袋装/.test(name))a.after(node('small','历史摘录'));
   const selectChart=()=>{
    active?.classList.remove('cycleActive');active=tr;tr.classList.add('cycleActive');
    showChart(host,name,s);
   };
   b.onclick=graph.onclick=()=>{selectChart();if(host.getBoundingClientRect().top<0)host.scrollIntoView({block:'start'})};
   graph.style.cursor='pointer';
   const score=rows.length+(stale?0:10000);
   if(score>best){best=score;initial=selectChart;}
  }
 }
 initial?.();
 const details=node('details');details.append(node('summary','自动检查记录与原文入口'));
 details.append(node('p','检查只统计本次新增记录。没有匹配的新报告时保留旧值。历史摘录及停报规格不再更新。'));
 const used=new Set(Object.entries(cycleData.metrics).filter(([id])=>id[0]===prefix).flatMap(([,m])=>m[2].split('、')));
 if(prefix==='W')used.add('W-C');
 for(const [id,info] of Object.entries(checks))if(cycleFeeds[prefix].includes(id)||(prefix==='W'&&/^\d{6}$/.test(id))){
  details.append(node('p',id+'　'+info.checked.slice(0,16).replace('T',' ')+'　新增 '+(info.added??'—')+' 条'+(info.error?' · '+(info.error==='LookupError'?'未找到匹配报告':'访问或解析异常 '+info.error):'')));
 }
 for(const [key,[name,url,note]] of Object.entries(cycleData.links)){
  if(!used.has(key.slice(0,3)))continue;
  const p=node('p'),a=link(key+' · '+name,url);a.target='_blank';a.rel='noopener';p.append(a,'　'+note);details.append(p);
 }
 panel.append(details);
}
window.addEventListener('resize',()=>document.querySelector('#cyclePanel:not([hidden]) .cyclePlot')?.redraw());
window.addEventListener('hashchange',openSector);
document.getElementById('rankPeriod').onchange=cycleTabs;
