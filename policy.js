'use strict';
const el=id=>document.getElementById(id);
function node(tag,text,cls){
 const n=document.createElement(tag);n.textContent=text||'';if(cls)n.className=cls;return n;
}
function link(label,url){
 const a=node('a',label+' ↗');
 if(/^https:\/\//.test(url)){a.href=url;a.target='_blank';a.rel='noopener noreferrer';}
 return a;
}
const days=(a,b)=>Math.round((Date.parse(a)-Date.parse(b))/86400000);
const today=new Date(Date.now()+8*3600000).toISOString().slice(0,10);
let rows=[],tab='全部';
const tabs={'全部':()=>true,'待核实':r=>!r.status&&days(today,r.day)<=60,'历史核验':r=>!!r.status,'吻合案例':r=>r.status==='吻合','旧闻':r=>!r.status&&days(today,r.day)>60};
function article(r){
 const card=node('article'),side=node('div','','side'),body=node('div');
 const old=days(today,r.day)>60;
 side.append(node('time',r.day),node('strong',r.media),node('span',r.status||(old?'旧闻 · 未核实':'待核实'),'pill '+(r.status==='吻合'?'ok':r.status==='金额不符'?'bad':'')));
 const meta=node('div','','meta');
 meta.append(node('span',r.topic,'tag'),node('span',r.kind||'消息报道'));
 if(r.confirmed)meta.append(node('span','相隔 '+days(r.confirmed,r.day)+' 天'));
 if(r.auto)meta.append(node('span','自动收录'));
 body.append(meta);
 if(/[\u4e00-\u9fff]/.test(r.title))body.append(node('h3',r.title));
 else{
  body.append(node('h3',r.note||'中国'+r.topic+'政策动向'),node('p',r.title,'sub'));
 }
 if(r.note&&/[\u4e00-\u9fff]/.test(r.title))body.append(node('p',r.note));
 if(r.result)body.append(node('p',r.confirmed+'　'+r.result,'result'));
 const foot=node('footer');
 const label=r.via?'原文 · Google 新闻跳转':r.url.includes('zaobao.com.sg')&&r.media!=='联合早报'?'中文报道 · 联合早报':'报道原文';
 foot.append(link(label,r.url));
 if(r.official)foot.append(link('官方文件',r.official));
 body.append(foot);
 if(r.links?.length){
  const d=node('details');d.append(node('summary','同一事件的其他报道（'+r.links.length+'）'));
  for(const x of r.links){const p=node('p');p.append(link(x.media+' · '+x.title,x.url));d.append(p);}
  body.append(d);
 }
 card.append(side,body);return card;
}
function render(){
 const keyword=el('search').value.trim().toLowerCase();
 const found=rows.filter(r=>(!el('topic').value||el('topic').value===r.topic)&&(!el('media').value||el('media').value===r.media)&&[r.title,r.note,r.result,r.topic,r.media].join(' ').toLowerCase().includes(keyword));
 const filters=el('filters');filters.replaceChildren();
 for(const [name,test] of Object.entries(tabs)){
  const b=node('button',name+' '+found.filter(test).length);
  b.setAttribute('aria-pressed',String(tab===name));b.onclick=()=>{tab=name;render();};filters.append(b);
 }
 const list=found.filter(tabs[tab]);
 el('news').replaceChildren(...list.map(article));
 if(!list.length)el('news').append(node('p','当前筛选下没有记录。','box'));
}
async function read(name){
 const r=await fetch('./data/'+name+'.json',{cache:'no-store'});if(!r.ok)throw Error(name);return r.json();
}
async function init(){
 const [data,manual]=location.protocol==='file:'?await new Promise((resolve,reject)=>{
  const script=document.createElement('script');script.src='./data/policy_snapshot.js';
  script.onload=()=>resolve(window.policySnapshot);script.onerror=reject;document.head.append(script);
 }):await Promise.all([read('policy'),read('policy_reviews')]);
 const sources=Object.entries(data.feeds),ok=sources.filter(([,v])=>typeof v==='number').length;
 const stamp=el('status');
 stamp.textContent='最近检查 '+data.checked.slice(0,16).replace('T',' ')+'（北京） · '+ok+'/'+sources.length+' 个入口可用';
 if(ok<sources.length||Date.now()-Date.parse(data.checked)>36*3600000)stamp.className='warn';
 if(!ok)stamp.textContent+=' · 保留上次记录';
 if(Date.now()-Date.parse(data.checked)>36*3600000)stamp.textContent+=' · 更新延迟';
 for(const [k,v] of sources)el('channels').append(node('span',k+' · '+(typeof v==='number'?v+' 条候选':v)));
 for(const x of manual)x.links=data.related?.[x.url]||[];
 rows=[...manual,...data.items.map(x=>({...x,auto:true}))].sort((a,b)=>b.day.localeCompare(a.day));
 for(const id of ['topic','media']){
  el(id).add(new Option(id==='topic'?'全部主题':'全部媒体',''));
  for(const val of new Set(rows.map(r=>r[id])))el(id).add(new Option(val,val));
  el(id).onchange=render;
 }
 el('search').oninput=render;
 el('reset').onclick=()=>{tab='全部';for(const id of ['topic','media','search'])el(id).value='';render();};
 render();
}
init().catch(()=>{el('status').textContent='新闻读取失败，请刷新页面重试。';});
