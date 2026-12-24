'use strict';
let quarterMode=false,quarterIndex,annualMetrics;
const quarterCache=new Map();
let reportFilter='all';
const reportQuarter=()=>quarterMode&&reportFilter!=='all'?Number(reportFilter[1]):0;
const reportStep=()=>reportQuarter()?4:1;
const reportMatch=t=>!reportQuarter()||t%4+1===reportQuarter();
const cumulativeReport=()=>quarterMode&&reportFilter.startsWith('h');
const reportName=()=>reportFilter==='h2'?'中报':reportFilter==='h3'?'三季报':'单季';
const cumulativeFields=['gross_margin','revenue_amount','revenue_growth','profit_amount','profit_growth','cashflow_amount','cash_profit_ratio'];
function periodText(t){
 if(cumulativeReport())return Math.floor(t/4)+reportName();
 return quarterMode?Math.floor(t/4)+'Q'+(t%4+1):String(t);
}
function quarterFile(id){
 if(!quarterCache.has(id))quarterCache.set(id,fetch('./data/quarter_'+id+'.json').then(r=>{
  if(!r.ok)throw Error('季度数据不可用（'+r.status+'）');
  return r.json();
 }).catch(e=>{quarterCache.delete(id);throw e;}));
 return quarterCache.get(id);
}
function quarterMetrics(){
 const out={};
 for(const [key,meta] of Object.entries({...annualMetrics,dividend_payout:annualMetrics.dividend_payout||{name:'股利支付率（估算）',unit:'%'},dividend_yield:annualMetrics.dividend_yield||{name:'分红率（股息率估算）',unit:'%'}})){
  const cumulative=['roe','roa','roic'].includes(key);
  const balance=['debt_ratio','goodwill_equity','nonperforming_loan_ratio','provision_coverage_ratio','core_tier1_capital_ratio'].includes(key);
  const special={
   dividend_payout:'近四季按除权日统计的已实施现金分红估算额 ÷ 近四季归母利润。分红缺失不填零，个股利润非正不计算。行业按有分红和利润的同一批公司汇总，包含亏损。',
   dividend_yield:'季末近365日现金分红估算额 ÷ 季末总市值，行情历史自2018年起。',
   gross_margin:'单季毛利 ÷ 单季营业收入，银行等缺失不填零。',
   cash_profit_ratio:'单季经营现金流净额 ÷ 单季归母利润，利润非正时不计算。',
   revenue_growth:'单季营业总收入与上年同期相比，上年同期须为正。',
   profit_growth:'单季归母利润与上年同期相比，上年同期须为正，本期亏损不计算增速。'
  };
  const label=cumulative?'年内累计':balance||key==='dividend_yield'?'季末':key==='dividend_payout'?'近四季':'单季';
  out[key]={name:meta.name+' · '+label,unit:meta.unit,periodLabel:'季度 · ',
   note:special[key]||(cumulative?'年初至报告期末的累计收益率，未年化。':balance?'报告期末披露值，缺失不补零。':'单季金额，二至四季度用年内累计值减前一季累计值。')};
  if(cumulativeReport()&&cumulativeFields.includes(key)){
   out[key].name=meta.name+' · '+reportName()+'累计';
   out[key].note=special[key]?.replaceAll('单季','年内累计')||'年初至报告期末的累计金额。';
  }
  if(key==='roe')out.quarter_roe={name:'ROE · 单季估算',unit:'%',periodLabel:'季度 · ',note:'单季归母净利润 ÷ 季初、季末归母净资产均值，未年化。缺少归母权益或权益非正时不计算。'};
 }
 return out;
}
async function financialApi(path,params){
 if(!quarterMode)return api(path,params);
 const {files,keys,start,end}=quarterIndex;
 const metric=params.metric,idx=keys.indexOf(metric)+1;
 if(!idx)throw Error('暂无该季度指标');
 const group=state.catalog.groups.find(g=>g.id===params.group);
 const codes=group?group.codes:[params.code];
 const profiles=new Map(state.catalog.stocks.map(s=>[s.code,s]));
 const chunks=await Promise.all([...new Set(codes.map(c=>files[c]).filter(n=>n!=null))].map(quarterFile));
 const records=Object.assign({},...chunks);
 const field=cumulativeFields.indexOf(metric);
 const useCumulative=cumulativeReport()&&field>=0;
 const source=useCumulative?Object.assign({},...await Promise.all([...new Set(codes.map(c=>files[c]).filter(n=>n!=null))].map(n=>quarterFile('ytd'+n)))):records;
 const column=useCumulative?field+1:idx;
 const stocks=codes.filter(c=>profiles.has(c)).map(code=>{
  const values=[],notes={};
  for(const row of source[code]||[]){
   if(!reportMatch(row[0]))continue;
   if(row[column]!=null)values.push([row[0],row[column]]);
   else if(metric==='profit_growth'&&row[useCumulative?4:keys.indexOf('profit_amount')+1]<0)notes[row[0]]='本期亏损';
   else notes[row[0]]='缺失或不适用';
  }
  const differences=useCumulative?[]:quarterIndex.differences?.[metric]?.[code]||[];
  return {...profiles.get(code),values,notes,differences};
 });
 if(!group)return stocks[0]||{...profiles.get(params.code),values:[],notes:{}};
 const byPeriod=new Map(),median=[],coverage=[],totals=[],sums=[];
 for(const s of stocks)for(const [t,v] of s.values){
  if(!byPeriod.has(t))byPeriod.set(t,[]);
  byPeriod.get(t).push(v);
 }
 const payout=metric==='dividend_payout';
 const aggregates=new Map();
 if(payout)for(const c of codes)for(const row of records[c]||[]){
  const profit=row[keys.indexOf('ttm_profit')+1],div=row[keys.indexOf('ttm_dividend')+1];
  if(profit==null)continue;
  const year=row[0],r=aggregates.get(year)||{year,available:0,matched:0,profit_yi:0,dividend_yi:0};
  r.available++;
  if(div!=null){r.profit_yi+=profit;r.dividend_yi+=div;r.matched++;}
  aggregates.set(year,r);
 }
 for(let t=start;t<=end;t++){
  if(!reportMatch(t))continue;
  if(payout){
   const r=aggregates.get(t);
   if(r?.matched){r.payout=r.profit_yi>0?100*r.dividend_yi/r.profit_yi:null;coverage.push(r);if(r.payout!=null)median.push([t,r.payout,r.matched]);}
   continue;
  }
  const a=byPeriod.get(t);
  if(!a)continue;
  a.sort((a,b)=>a-b);
  const n=a.length,m=(a[Math.floor(n/2)]+a[Math.floor((n-1)/2)])/2;
  median.push([t,m,n]);
  if(metric.endsWith("_amount"))sums.push([t,a.reduce((x,y)=>x+y,0)]);
  totals.push([periodText(t),...(metric.endsWith('_amount')?[fmt(a.reduce((x,y)=>x+y,0),2)]:[]),fmt(m,2),n+' / '+stocks.length]);
 }
 const top3_codes=stocks.filter(s=>s.current_cap&&s.cap_yi>0&&s.values.length).sort((a,b)=>b.cap_yi-a.cap_yi).slice(0,3).map(s=>s.code);
 return {stocks,median,sums,coverage:payout&&coverage.length?coverage:null,totals,
  reference_label:payout?'行业近四季股利支付率估算':'行业中位数',
  method:'按当前申万行业名单回溯，各季只统计有效样本，不随勾选改变。',
  selection:{best_code:null,top3_codes,best_status:'季度模式仅标注市值前三，年度优选见年度模式。'}};
}
function showQuarterTotals(rows){
 const box=$('quarterTotals');
 box.hidden=!rows?.length;box.replaceChildren();
 if(box.hidden)return;
 const sum=state.metric.endsWith('_amount');
 box.append(companyElement('summary','行业季度'+(sum?'合计、':'')+'中位数与样本数'));
 if(sum){
  box.append(companyElement('p','行业'+reportName()+'合计（亿元） · 按当前行业名单回溯，样本数随披露变化。','muted'),miniChart(state.data.sums,'行业'+reportName()+'合计','亿元'));
  box.ontoggle=()=>{const chart=box.querySelector('.company-chart-scroll');if(chart&&box.open)chart.scrollLeft=chart.scrollWidth;};
 }
 box.append(companyTable(['季度',...(sum?['合计（亿元）']:[]),'中位数（'+unit()+'）','有效 / 当前成分'],[...rows].reverse()));
}
async function switchPeriod(next,filter=$('reportFilter').value){
 if(!state.catalog||state.loading||(next===quarterMode&&filter===reportFilter)){$('reportFilter').value=reportFilter;return;}
 $('reportFilter').disabled=true;
 const buttons=[$('annualMode'),$('quarterMode')];
 buttons.forEach(b=>b.disabled=true);
 try{
  if(next){
   message('正在读取季度财报…');
   quarterIndex=await quarterFile('index');
   const codes=state.catalog.groups.find(g=>g.id===groupId()).codes.concat([...state.stocks.keys()]);
   const ids=[...new Set(codes.map(c=>quarterIndex.files[c]).filter(x=>x!=null))];
   await Promise.all(ids.flatMap(id=>filter.startsWith('h')?[quarterFile(id),quarterFile('ytd'+id)]:[quarterFile(id)]));
  }
  annualMetrics??=state.catalog.metrics;
  quarterMode=next;
  reportFilter=filter;
  $('reportChoice').hidden=!next;
  state.catalog={...state.catalog,metrics:next?quarterMetrics():annualMetrics};
  const current=$('metric').value;
  $('metric').replaceChildren();
  for(const [k,m] of Object.entries(state.catalog.metrics))option($('metric'),k,m.name+'（'+m.unit+'）');
  $('metric').value=state.catalog.metrics[current]?current:'roe';
  buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(Boolean(i)===next)));
  let start=quarterIndex.start,end=quarterIndex.end;
  while(!reportMatch(start))start++;
  while(!reportMatch(end))end--;
  $('periodHint').textContent=next?periodText(start)+' – '+periodText(end)+' · 东方财富公开财报 · '+(cumulativeReport()?'金额和毛利率按年内累计':'金额和毛利率按单季')+'，同比对照上年同期。':'';
  clearFilterInputs();companyView.epoch++;
  await load(true);
 }catch(e){message('切换失败：'+e.message);}
 finally{$("reportFilter").disabled=false;$("reportFilter").value=reportFilter;buttons.forEach(b=>b.disabled=false);}
}
window.addEventListener('DOMContentLoaded',()=>{
 $('reportFilter').onchange=()=>switchPeriod(true);
 $('annualMode').onclick=()=>switchPeriod(false);
 $('quarterMode').onclick=()=>switchPeriod(true);
});
