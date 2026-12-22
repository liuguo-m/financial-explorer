"""Commodity page supplementary series. Use --industry to refresh a single sector."""
import argparse
import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests

ROOT = Path(__file__).resolve().parents[1]/'data'
PATH = ROOT/'cycles.json'
TZ = timezone(timedelta(hours=8))
COMPANIES = {'600519':'贵州茅台','000858':'五粮液','000568':'泸州老窖',
             '603369':'今世缘','002304':'洋河股份','600809':'山西汾酒'}
EM = 'https://datacenter-web.eastmoney.com/api/data/v1/get'


def get(url, **params):
    time.sleep(.8)
    response = requests.get(url, params=params, timeout=(5,12))
    response.raise_for_status()
    return response


def html(url):
    return BeautifulSoup(get(url).content.decode('utf8'), 'html.parser')


def store(data, key, label, unit, period, value, source, url, freq='周', note=''):
    if value is None or not math.isfinite(value) or date.fromisoformat(period)>datetime.now(TZ).date():
        raise ValueError('Invalid observation')
    series = data['series'].setdefault(key+' '+label,dict(unit=unit,source=source,freq=freq,rows={}))
    if (unit,source,freq)!=(series['unit'],series['source'],series['freq']):
        raise ValueError('Series mismatch')
    row = dict(value=value,url=url)
    if note:
        row['note']=note
    old = series['rows'].get(period)
    if old and old['value'] != value:
        data.setdefault('revisions',[]).append([key,label,period,old,datetime.now(TZ).isoformat()])
    if not old or old['value'] != value:
        series['rows'][period]=row


def milk(data, text, url):
    m=re.search(r'采集日为(\d+)月(\d+)日',text)
    price=re.search(r'10个主产省份生鲜乳平均价格([\d.]+)元/公斤',text)
    published=re.search(r'日期：(20\d\d-\d\d-\d\d)',text)
    if not (m and price and published):
        return 0
    day=date.fromisoformat(published[1])
    period=date(day.year-(int(m[1])>day.month),int(m[1]),int(m[2]))
    if not 0 <= (day-period).days <= 30:
        return 0
    store(data,'D02','10 个主产省生鲜乳均价','元/公斤',str(period),float(price[1]),'农业农村部',url,note='发布于 '+published[1])
    return 1


def cement_text(soup):
    body=soup.select_one('#text')
    if not body or not soup.title:
        raise ValueError('Missing article body')
    return ''.join((soup.title.get_text()+body.get_text()).split())


def cement(data, text, url):
    m=re.search(r'/a/(\d{6})\d{2}/',url)
    if not m or '全国水泥价格' not in text[:130] or '周报' not in text[:130]:
        return 0
    day=datetime.strptime(m[1],'%y%m%d').date()
    if '概述：' in text:
        text=text.split('概述：',1)[1]
    n=0
    for key,label,pattern,unit in [
        ('C01','全国水泥出库量',r'出库量(?:为|降至|达)?([\d.]+)万吨','万吨'),
        ('C02','全国窑线运转率',r'(?:全国|供给端)窑线运转率(?:为|降至|升至|达)?([\d.]+)%','%'),
        ('C03','全国水泥价格指数',r'全国水泥价格指数(?:报|为|收于)?([\d.]+)元/吨','元/吨')]:
        match=re.search(pattern,text)
        if match:
            store(data,key,label,unit,str(day),float(match[1]),'百年建筑',url,note='周报发布日，运转率受季节性错峰影响')
            n+=1
    return n


def solar(data,soup,url):
    n=0
    for table in soup.select('table'):
        if table.find('table'):
            continue
        stamp=table.find_previous(string=re.compile(r'20\d\d/\d+/\d+更新'))
        if not stamp:
            continue
        day=datetime.strptime(stamp.strip(),'%Y/%m/%d更新').date()
        rows=[[c.get_text(strip=True) for c in tr.select('th,td') if c.get_text(strip=True)] for tr in table.select('tr')]
        if not rows or rows[0][:4]!=['项目','高点','低点','均价']:
            continue
        for cells in rows[1:]:
            if len(cells)<4 or '(RMB)' not in cells[0]:
                continue
            label=cells[0].replace('(RMB)','').strip()
            unit=next((v for k,v in [('硅片','元/片'),('电池片','元/W'),('组件','元/W'),('料','元/kg'),('颗粒硅','元/kg')] if k in label),None)
            if unit and all(re.fullmatch(r'\d+(?:\.\d+)?',v) for v in cells[1:4]) and float(cells[2])<=float(cells[3])<=float(cells[1]):
                store(data,'S03',label,unit,str(day),float(cells[3]),'集邦新能源',url,note='人民币均价，按表格更新日')
                n+=1
    return n


def quarterly_ratio(period, cash, income):
    prev={'06-30':'03-31','09-30':'06-30','12-31':'09-30'}.get(period[5:])
    a,b=cash.get(period),income.get(period)
    if a is None or b is None:
        return None
    if prev:
        key=period[:5]+prev
        if cash.get(key) is None or income.get(key) is None:
            return None
        a-=cash[key]
        b-=income[key]
    return round(a/b*100,2) if b>0 else None


def liquor(data,code,limit):
    sec=code+('.SH' if code.startswith('6') else '.SZ')
    link='https://emweb.eastmoney.com/PC_HSF10/NewFinanceAnalysis/Index?type=web&code='+sec[-2:]+code
    fields={}
    for table,key in [('BALANCE','CONTRACT_LIAB'),('CASHFLOW','SALES_SERVICES'),('INCOME','OPERATE_INCOME')]:
        rows=get(EM,reportName='RPT_F10_FINANCE_G'+table,columns='ALL',filter=f'(SECUCODE="{sec}")',
                 pageSize=limit,sortColumns='REPORT_DATE',sortTypes=-1).json()['result']['data']
        if not rows or any(r['SECUCODE']!=sec for r in rows):
            raise ValueError('Missing financials')
        fields[key]={r['REPORT_DATE'][:10]:r[key] for r in rows if r[key] is not None}
        if not fields[key]:
            raise ValueError('Missing field '+key)
    for day,value in fields['CONTRACT_LIAB'].items():
        store(data,'W02',COMPANIES[code]+' · 合同负债','亿元',day,round(value/1e8,4),'东方财富',link,'季','合并报表期末数')
    for day in fields['OPERATE_INCOME']:
        ratio=quarterly_ratio(day,fields['SALES_SERVICES'],fields['OPERATE_INCOME'])
        if ratio is not None:
            store(data,'W03',COMPANIES[code]+' · 单季销售收现比','%',day,ratio,'东方财富',link,'季','销售收现与营业收入分别差分后相除，可超过 100%')


def update(data, sector=None, backfill=False, weekly_reports=False):
    def url(k):
        return data['links'][k][1]
    def run(k,fn):
        status=data.setdefault('checks',{}).setdefault(k,{})
        status['checked']=datetime.now(TZ).isoformat(timespec='minutes')
        before=sum(len(s['rows']) for s in data['series'].values())
        try:
            fn()
            status.update(ok=status['checked'],error=None)
        except Exception as exc:
            status['error']=type(exc).__name__
            print(k,type(exc).__name__,flush=True)
        status['added']=sum(len(s['rows']) for s in data['series'].values())-before
    if weekly_reports:
        from cycle_sources import agriculture
        run('国信证券',lambda:agriculture(data))
        return
    def reports(k,pattern,parser):
        links=[]
        for a in html(url(k)).select('a[href]'):
            u=urljoin(url(k),a['href'])
            if re.search(pattern,a.get_text(strip=True)) and u.startswith(url(k).split('/',3)[0]+'//'+url(k).split('/')[2]+'/') and u not in links:
                links.append(u)
        if not links:
            raise ValueError('No release')
        failures=[]
        for u in links[:12 if backfill else 3]:
            if not backfill and u in data.get('processed',[]):
                continue
            try:
                article=html(u)
                text=cement_text(article) if k=='C-A' else ''.join(article.stripped_strings).replace(' ','')
                count=parser(data,text,u)
                if count < (3 if k=='C-A' else 1):
                    raise ValueError('Missing data')
            except (ValueError,requests.RequestException) as exc:
                failures.append(exc)
                continue
            data.setdefault('processed',[]).append(u)
        data['processed']=list(dict.fromkeys(data.get('processed',[])))[-200:]
        if failures:
            raise failures[0]
    if sector in (None,'原奶'):
        run('D-B',lambda:reports('D-B','畜产品和饲料集贸市场价格',milk))
    if sector in (None,'水泥'):
        run('C-A',lambda:reports('C-A','百年建筑周报：全国水泥价格',cement))
    if sector in (None,'光伏'):
        def prices():
            if not solar(data,html(url('S-D')),url('S-D')):
                raise ValueError('No prices')
        run('S-D',prices)
    if sector in (None,'白酒'):
        for code in COMPANIES:
            run(code,lambda:liquor(data,code,48 if backfill else 6))
    from cycle_sources import refresh
    refresh(data,sector,backfill,run)


def save(data):
    tmp=PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1,sort_keys=True)+'\n',encoding='utf8')
    tmp.replace(PATH)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--industry',choices=['水泥','光伏','白酒','原奶','生猪','造纸','浮法玻璃','纯碱'])
    parser.add_argument('--backfill',action='store_true')
    parser.add_argument('--weekly-reports',action='store_true')
    args=parser.parse_args()
    data=json.loads(PATH.read_text(encoding='utf8'))
    update(data,args.industry,args.backfill,args.weekly_reports)
    save(data)
