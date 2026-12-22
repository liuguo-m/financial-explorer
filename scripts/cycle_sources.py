"""Dated observations from public industry reports. No interpolation across sources."""
import calendar
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote, urljoin
from bs4 import BeautifulSoup
import requests
from cycle_data import TZ, get, store


def clean(node):
    return re.sub(r'[\s\u200b-\u200f\u2060-\u206f]', '', node.get_text()).replace('−','-')


def month_end(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])


def relative(day, m, d=None):
    m = int(m)
    y = day.year - (m > day.month)
    return date(y,m,int(d)) if d else month_end(y,m)


def writer(data, source, url, published):
    def put(key, label, unit, day, val, freq='周', note=''):
        value = float(val.replace(',','') if isinstance(val,str) else val)
        if not 0 <= (published-day).days <= 100 or (unit!='%' and '利润' not in label and '毛利' not in label and '增量' not in label and value<=0):
            return
        rows=data['series'].get(key+' '+label,{}).get('rows',{})
        if str(day) in rows:
            return
        store(data,key,label,unit,str(day),value,source,url,freq,note)
    return put


def east_asia(data, title, url, text):
    match=re.search(r'(20\d{6})(?=20\d\d\.|$)',title)
    if not match:
        return
    day=datetime.strptime(match[1],'%Y%m%d').date()
    put=writer(data,'东亚期货',url,day)
    def weekly(key,label,unit,pattern):
        m=re.search(pattern,text)
        if m:
            put(key,label,unit,day,m[1],note='按周报标记日')
    if '纯碱' in title and '玻璃' not in title:
        weekly('A01','国内纯碱周产量','万吨',r'本周，?(?:周内)?(?:国内)?纯碱产量(?:为)?([\d.]+)万吨')
        weekly('A03','华东联碱毛利（隆众）','元/吨',r'隆众华东联碱毛利([-+\d.]+)元/吨')
        weekly('A03','华北氨碱毛利（隆众）','元/吨',r'华北氨碱毛利([-+\d.]+)元/吨')
        weekly('A03','联碱法理论利润（双吨）','元/吨',r'联碱法纯碱理论利润[（(]双吨[）)]为?([-+\d.]+)元/吨')
        weekly('A03','氨碱法理论利润','元/吨',r'氨碱法纯碱理论利润为?([-+\d.]+)元/吨')
        m=re.search(r'截至(20\d\d)年(\d+)月(\d+)日，国内纯碱厂家总库存为?([\d.]+)万吨',text)
        if m:
            put('A02','国内纯碱厂家库存','万吨',date(*map(int,m.groups()[:3])),m[4])
        elif '截至本周四，国内纯碱厂家总库存' in text and day.weekday() in (3,4,5,6):
            stock=re.search(r'截至本周四，国内纯碱厂家总库存([\d.]+)万吨',text)
            if stock:
                put('A02','国内纯碱厂家库存','万吨',day-timedelta(days=day.weekday()-3),stock[1],note='报告明确为本周四')
        else:
            weekly('A02','纯碱厂库（按报告周）','万吨',r'本周，?(?:国内纯碱厂家总库存|纯碱厂库)([\d.]+)万吨')
    elif '玻璃' in title and '纯碱' not in title:
        weekly('G01','全国浮法玻璃周产量','万吨',r'全国浮法玻璃产量为?([\d.]+)万吨')
        for key,label,unit,pattern in [
            ('G02','浮法玻璃样本企业总库存','万重箱',r'全国浮法玻璃样本企业总库存为?([\d.]+)万重(?:量)?箱'),
            ('G03','深加工样本企业订单天数均值','天',r'深加工样本企业订单天数均值为?([\d.]+)天')]:
            m=re.search(r'截(?:至|止到?)(20\d{6})，'+pattern,text)
            if m:
                put(key,label,unit,datetime.strptime(m[1],'%Y%m%d').date(),m[2],'周' if key=='G02' else '半月')
    elif '多晶硅' in title:
        weekly('S02','多晶硅工厂库存','万吨',r'工厂库存为?([\d.]+)万吨')
    elif '生猪' in title:
        weekly('P03','自繁自养利润（母猪50头以下）','元/头',r'自繁自养模式母猪50头以下规模出栏肥猪利润为([-+\d.]+)元/头')
        weekly('P03','自繁自养利润（母猪50头以下）','元/头',r'本周小于50头自繁自养利润为([-+\d.]+)元/头')
        weekly('P03','自繁自养利润（母猪5000头以上）','元/头',r'大于5000头自繁自养利润为([-+\d.]+)元/头')
        m=re.search(r'(20\d\d)年(\d+)月涌益数据能繁母猪存栏(\d{6,7})头，月环比([+-]?[\d.]+)%',text)
        if m:
            period=month_end(int(m[1]),int(m[2]))
            put('P02','涌益样本能繁母猪存栏','头',period,m[3],'月','东亚期货转述，非全国总量')
            writer(data,'涌益',url,day)('P02','涌益 · 能繁母猪存栏环比','%',period,m[4],'月','东亚期货转述')


OUTPUT_TABLES={
    '纯碱':('a02090l','A01','纯碱（碳酸钠）','万吨'),
    '光伏':('a02092e','S01','太阳能电池（光伏电池）','万千瓦'),
}


def production(data, industry, soup, today):
    code,key,product,unit=OUTPUT_TABLES[industry]
    url='https://s.askci.com/data/industry/'+code+'/'
    if product+'产量' not in clean(soup.title):
        raise ValueError('Wrong product')
    table=next(t for t in soup.select('table') if '当月产量('+unit+')' in clean(t))
    points={}
    for tr in table.select('tr'):
        cells=[clean(c) for c in tr.select('td')]
        if len(cells)!=6 or not re.fullmatch(r'20\d\d年\d+月',cells[1]):
            continue
        y,m=map(int,re.findall(r'\d+',cells[1]))
        day=month_end(y,m)
        if day>today or y<2015 or m<3 or not re.fullmatch(r'\d+(?:\.\d+)?',cells[2]):
            continue
        value=float(cells[2])
        if value<=0 or (day in points and points[day]!=value):
            raise ValueError('Invalid monthly output')
        points[day]=value
    if len(points)<6:
        raise LookupError('No output table')
    for day,value in points.items():
        store(data,key,'全国'+product+'月产量',unit,str(day),value,'中商产业研究院',url,'月（3–12月）',
              '规模以上工业当月产量，1–2月合并披露，不拆分。'+('光伏电池产量，不代表组件产能利用率。' if key=='S01' else '与周度调研分列。'))


def dairy_bulletin(data,soup,url):
    body=soup.select_one('#content') or soup.select_one('.content')
    if not body:
        return False
    s=clean(body)
    pub=re.search(r'20\d\d-\d\d-\d\d',clean(soup.select_one('.attr') or soup))
    m=re.search(r'采集日为(\d+)月(\d+)日',s)
    price=re.search(r'10个(?:奶牛)?主产省(?:份|（区）|\(区\))?生鲜乳平均价格为?(\d+\.\d+)元/公斤',s)
    if not (pub and m and price and 1<float(price[1])<8):
        return False
    day=date.fromisoformat(pub[0])
    sample=relative(day,m[1],m[2])
    if not 0<=(day-sample).days<=90:
        return False
    writer(data,'农业农村部',url,day)('D02','10 个主产省生鲜乳均价','元/公斤',sample,price[1],
        note='农业部门集贸市场监测，按采集日。转载于 '+pub[0])
    return True


def dairy_index(data,base,pattern):
    urls={}
    for a in soup_at(base).select('a[href]'):
        link=urljoin(base,a['href'])
        if re.search(pattern,clean(a)) and link.startswith(base.split('/',3)[0]+'//'+base.split('/')[2]+'/'):
            urls[link]=clean(a)
    def parse(url,title):
        if not dairy_bulletin(data,soup_at(url),url):
            raise LookupError('No dated milk price')
        mark(data,url)
    crawl(data,dict(list(urls.items())[:3]),parse)


def silicon_review(data,text,url):
    # Separate domestic ranges by grade. A quoted spread is not an average trade.
    stamp=re.fullmatch(r'https://www\.infolink-group\.com/energy-article/cn/pv-spot-price-(20\d{6})',url)
    if not stamp or '更新日期' not in text:
        return
    day=datetime.strptime(stamp[1],'%Y%m%d').date()
    article=text.split('更新日期',1)[1]
    if day.strftime('%B%d,%Y') not in article[:25]:
        return
    put=writer(data,'InfoLink',url,day)
    section=article.split('|硅片')[0][:900]
    grades={'单晶用硅料':'单晶用料','单晶用料':'单晶用料','多晶用料':'多晶用料',
            '致密块料':'致密料','致密料':'致密料','致密复投料':'致密复投料',
            '颗粒硅':'颗粒硅','N型复投料':'N型复投料','多晶硅料':'多晶硅料'}
    for sentence in re.split(r'[。|；]',section):
        if re.search('预计|预期|将会|下周|不排除|有望|可能|目标价|有机会|预测|传闻|试探|希望|拟定|海外|美元|美金|前期|意向|预估|小方锭',sentence):
            continue
        for m in re.finditer(r'每公斤(\d{2,3}(?:\.\d+)?)[-~至－–—～](\d{2,3}(?:\.\d+)?)(?:元人民币|人民币|元范围|元区间)',sentence):
            prefix=sentence[:m.start()]
            match=re.search('('+'|'.join(grades)+r')([^，、]{0,18})$',prefix)
            if not match or re.search('幅度|涨幅|跌幅|价差|降幅|上涨|下跌|下滑|上调|下调|调降|成本|增幅|涨价|跌价|小幅|不含税|增减',match[2]):
                continue
            if not 15<=float(m[1])<=float(m[2])<=400:
                continue
            for bound,v in [('下限',m[1]),('上限',m[2])]:
                put('S03',grades[match[1]]+'周评价格区间'+bound,'元/公斤',day,v,
                    note='InfoLink 周评披露的国内人民币区间，按报告日标记，非成交均价。')


def infolink(data):
    index=get('https://www.infolink-group.com/sitemap.xml').text
    urls=re.findall(r'<loc>(https://www\.infolink-group\.com/energy-article/cn/pv-spot-price-20\d{6})</loc>',index)
    def parse(url,title):
        soup=soup_at(url)
        text=''.join(soup.get_text('|',strip=True).split())
        if '更新日期' not in text:
            raise LookupError('Missing review')
        silicon_review(data,text,url)
        mark(data,url)
    crawl(data,dict.fromkeys(sorted(set(urls),reverse=True)[:3]),parse)


def research(data,title,url,s):
    day=date.fromisoformat(re.search(r'20\d\d-\d\d-\d\d',title)[0])
    if '农林牧渔' in title:
        # Accept only explicitly dated national totals, never sample herd sizes.
        put=writer(data,'公开统计及研报',url,day)
        for m in re.finditer(r'(?<!\d)(?:20)?(\d\d)(?:Q([1-4])|年(\d{1,2})月)末，?全国(?:生猪存栏\d+万头[^。]{0,38}。)?能繁母猪存栏量?为?(\d{4})万头',s):
            month=int(m[2])*3 if m[2] else int(m[3])
            if not 1<=month<=12 or not 2000<int(m[4])<6000 or re.search('预计|预测|推算',s[max(0,m.start()-14):m.start()]):
                continue
            put('P02','全国能繁母猪存栏（官方披露）','万头',month_end(2000+int(m[1]),month),m[4],'月',title[:76])
    if '华安证券' in title:
        put=writer(data,'华安证券',url,day)
        for group,field in [('T01','每吨毛利'),('T02','月度企业库存天数'),('T03','价格')]:
            for m in re.finditer(r'((?:[\u4e00-\u9fa5]{2,5}/)+[\u4e00-\u9fa5]{2,5})'+field+r'分别为([-\d./]+)(?:元/吨|天)',s):
                names=m[1].split('/')
                vals=m[2].split('/')
                dates=re.findall(r'截至(20\d\d)年(\d+)月(\d+)日',s[:m.start()])
                if not dates or len(vals)!=len(names) or not set(names)&{'双铜纸','白卡纸','双胶纸','针叶浆','废黄板纸'}:
                    continue
                for name,v in zip(names,vals):
                    put(group,name+' · '+field,'天' if group=='T02' else '元/吨',date(*map(int,dates[-1])),v,'月' if group=='T02' else '周')
    if '申银万国' in title:
        put=writer(data,'申万宏源研究',url,day)
        m=re.search(r'(\d+)月(\d+)日，?茅台批价散瓶(\d+)元[^。]{0,28}整箱批价(\d+)元',s)
        if m:
            when=relative(day,m[1],m[2])
            for i,name in enumerate(['散瓶','整箱']):
                put('W01','茅台批价（'+name+'）','元/瓶',when,m[3+i])
            for name in ['五粮液','国窖1573']:
                price=re.search(name+r'批价约?(\d+)元',s[m.end():m.end()+180])
                if price:
                    put('W01',name+'周批价（约）','元/瓶',when,price[1])
    if '华泰证券' in title or '中信建投' in title:
        m=re.search(r'(\d{1,2})月末?，?(?:全国)?奶牛总?存栏[^。]{0,95}?后备牛环比([+-][\d.]+)万头',s)
        if m:
            broker='华泰证券' if '华泰证券' in title else '中信建投'
            writer(data,broker,url,day)('D01','后备奶牛存栏月增量'+('' if broker=='华泰证券' else '（中信建投）'),'万头',relative(day,m[1]),m[2],'月')
    if '中银国际证券' in title:
        put=writer(data,'中银国际证券',url,day)
        m=re.search(r'截至(\d+)月(\d+)日，国内生鲜乳价格([\d.]+)元/公斤',s)
        if m:
            put('D02','国内生鲜乳价格（中银）','元/公斤',relative(day,m[1],m[2]),m[3])
        m=re.search(r'(\d+)月第一周社会奶交易价[^。]{0,30}宁夏、陕西、甘肃社会奶价[^。]{0,35}至([\d.]+)-([\d.]+)元/公斤',s)
        if m and float(m[2])<=float(m[3]):
            for label,value in [('下限',m[2]),('上限',m[3])]:
                put('D03','宁陕甘社会奶价区间'+label,'元/公斤',relative(day,m[1],7),value,note='荷斯坦，月第一周按7日标记')
    if '天风证券' in title:
        m=re.search(r'(\d+)月卓创、涌益、钢联产能去化幅度分别为([+-]?[\d.]+)%、([+-]?[\d.]+)%、([+-]?[\d.]+)%',s)
        if m:
            for i,org in enumerate(['卓创','涌益','钢联']):
                writer(data,org,url,day)('P02',org+' · 能繁母猪存栏环比','%',relative(day,m[1]),m[i+2],'月','天风证券转述，机构样本独立')
    if '开源证券' in title:
        m=re.search(r'(\d+)月(\d+)日猪料比价为[^。]{1,20}。自繁自养头均利润([+-]?[\d.]+)元/头',s)
        if m:
            writer(data,'开源证券',url,day)('P03','自繁自养头均利润（开源）','元/头',relative(day,m[1],m[2]),m[3])


def flash(data, item):
    url=(item.get('inArticleUrl') or '').replace('http://','https://')
    if not re.match(r'https://[\w.-]+\.mysteel\.com/',url):
        return
    day=date.fromisoformat(item['publishTime'][:10])
    put=writer(data,'Mysteel',url,day)
    s=item['content']
    m=re.search(r'(20\d\d)年(\d+)月光伏组件国内企业产能利用率[为在]?([\d.]+)%',s)
    if m and '预计' not in s[:m.start()] and 0<float(m[3])<=100:
        put('S01','组件产能利用率','%',month_end(int(m[1]),int(m[2])),m[3],'月')
    m=re.search(r'截至(?:20\d\d年)?(\d+)月(\d+)日，国内生猪养殖利润数据[^。]{0,100}?自繁自养利润为([+-]?[\d.]+)元/头',s)
    if m:
        put('P03','自繁自养利润（日度）','元/头',relative(day,m[1],m[2]),m[3],'日')


def nbs(data, product, period, price, url):
    product=re.sub(r'注\d+$','',product)
    group={'普通硅酸盐水泥':'C03','浮法平板玻璃':'G01','多晶硅':'S03','纸浆':'T03','瓦楞纸':'T03'}.get(product.split('（')[0])
    if group:
        store(data,group,product+' · 旬价','元/千克' if group=='S03' else '元/吨',period,price,'国家统计局',url,'旬')



def guosen(data, soup, url):
    s=clean(soup)
    m=re.search(r'20\d\d-\d\d-\d\d',s)
    if not m or not re.search('农(?:业|产品)研究跟踪系列报告',s):
        return
    day=date.fromisoformat(m[0])
    put=writer(data,'钢联',url,day)
    for table in soup.select('table'):
        if '新生仔猪数量' not in clean(table):
            continue
        months=weeks=[]
        for tr in table.select('tr'):
            cells=[clean(c) for c in tr.select('td,th')]
            if '新生仔猪数量' in cells:
                months=[month_end(*map(int,c.split('-'))) for c in cells if re.fullmatch(r'20\d\d-\d{1,2}',c)]
            if '中期指标' in cells:
                weeks=[datetime.strptime(c,'%Y/%m/%d').date() for c in cells if re.fullmatch(r'20\d\d/\d+/\d+',c)]
            for name,periods,key,label,unit,freq in [
                ('钢联',months,'P01','定点样本新生仔猪数','万头','月'),
                ('自繁自养利润(元/头)',weeks,'P03','自繁自养利润','元/头','周')]:
                if name in cells and len(periods)==2 and '钢联数据' in cells:
                    for d,v in zip(periods,cells[cells.index(name)+1:]):
                        if re.fullmatch(r'-?\d+(?:\.\d+)?',v):
                            put(key,label,unit,d,v,freq,'国信证券转述钢联样本')
        break
    milk=re.search(r'宁夏等地合同外散奶成交价[^。，]{0,10}?([\d.]+)元/(?:kg|公斤)左右',s)
    if milk:
        writer(data,'国信证券',url,day)('D03','宁夏等地合同外散奶成交价（约）','元/公斤',day,milk[1],note='报告日近似报价')


def changjiang(data,s,url,day):
    put=writer(data,'长江期货',url,day)
    m=re.search(r'(上周五|昨日)玻璃日熔量([\d,]+)吨/天',s)
    if m:
        d=day-timedelta(days=day.weekday()+3 if m[1]=='上周五' else 1)
        put('G01','浮法玻璃日熔量','吨/日',d,m[2])
    m=re.search(r'截至(\d+)月(\d+)日，全国80家玻璃样本生产厂库存([\d,.]+)万重量箱',s)
    if m:
        put('G02','全国 80 家玻璃厂库存','万重量箱',relative(day,m[1],m[2]),m[3])
    m=re.search(r'(\d+)月([上中下])旬玻璃深加工订单天数([\d.]+)天',s)
    if m:
        put('G03','深加工订单天数','天',relative(day,m[1],{'上':10,'中':20}.get(m[2])),m[3],'旬','按旬末标记')


def soup_at(url,encoding='utf8'):
    return BeautifulSoup(get(url).content.decode(encoding,'ignore'),'html.parser')


def crawl(data, urls, parse):
    seen=data.setdefault('parsedReports',[])
    if not urls:
        raise LookupError('No matching titles')
    failed=[]
    for url,title in urls.items():
        if url in seen:
            continue
        try:
            parse(url,title)
        except Exception as exc:
            failed.append(exc)
            continue
    if failed:
        raise failed[0]


def mark(data, url):
    if any(row['url']==url for s in data['series'].values() for row in s['rows'].values()):
        data['parsedReports']=list(dict.fromkeys(data.get('parsedReports',[])+[url]))[-300:]


def ea_reports(data,sector,limit):
    import fitz
    def download(url):
        try:
            return get(url).content
        except requests.Timeout:
            response=requests.get(url,timeout=(8,28))
            response.raise_for_status()
            return response.content
    base='https://www.eafutures.com/yjzx.html?type=77&page='
    urls={}
    for page in range(1,limit+1):
        try:
            soup=BeautifulSoup(download(base+str(page)).decode('utf8'),'html.parser')
        except requests.RequestException:
            if not urls:
                raise
            break
        for a in soup.select('a.list[href]'):
            title=clean(a)
            url=urljoin(base,a['href'])
            if url.startswith('https://www.eafutures.com/preview?') and any(
                    v in title and sector in (None,k) for k,v in [('生猪','生猪'),('纯碱','纯碱'),('浮法玻璃','玻璃'),('光伏','多晶硅')]):
                urls[url]=title
    def read(url,title):
        with fitz.open(stream=download(url),filetype='pdf') as doc:
            text='\n'.join(''.join(doc[i].get_text().split()) for i in range(min(6,len(doc))))
        east_asia(data,title,url,text)
        mark(data,url)
    crawl(data,urls,read)


def sina(data,q,org):
    base='https://stock.finance.sina.com.cn/stock/go.php/vReport_List/kind/search/index.phtml?t1=5&title='+quote(q.encode('gbk'))
    urls={}
    for a in soup_at(base,'gb18030').select('a[href*=vReport_Show]'):
        title=a.find_parent('tr').get_text(' ',strip=True)
        url=urljoin(base,a['href']).replace('http://','https://')
        if re.search(org,title) and url.startswith('https://stock.finance.sina.com.cn/'):
            urls[url]=title
    def read(url,title):
        research(data,title,url,clean(soup_at(url,'gb18030')))
        mark(data,url)
    crawl(data,dict(list(urls.items())[:8]),read)


def agriculture(data):
    base='https://jinguxun.com/user/152'
    urls={urljoin(base,a['href']):clean(a) for a in soup_at(base).select('a[href^="/article/news/"]')
          if re.search('农(?:业|产品)研究跟踪系列报告',clean(a))}
    def read(url,title):
        guosen(data,soup_at(url),url)
        mark(data,url)
    crawl(data,urls,read)


def glass(data):
    base='https://x.qhkch.com/reports/viewpoint?variety=玻璃'
    urls={}
    for entry in soup_at(base).select('.viewpoint'):
        a=entry.select_one('a[href*=reportId]')
        m=re.search(r'长江期货.*?发布日期：(20\d\d-\d\d-\d\d)',clean(entry))
        if a and m and a['href'].startswith('/reports/'):
            urls[urljoin(base,a['href'])]=date.fromisoformat(m[1])
    def read(url,day):
        changjiang(data,clean(soup_at(url)),url,day)
        mark(data,url)
    crawl(data,urls,read)


def flashes(data,query,today):
    response=requests.post('https://search.mysteel.com/searchapi/search/searchFlashNews',
        json=dict(query=query,breedId='',platform='msite',startTime=str(today-timedelta(days=80 if '光伏' in query else 5))+' 00:00:00',
                  endTime=str(today)+' 23:59:59',pageSize=50,sortType=2,pageNo=1),
        headers={'token':'-1','Origin':'https://m.mysteel.com','Referer':'https://m.mysteel.com/'},timeout=(5,12))
    response.raise_for_status()
    items=response.json()['dataList']
    if not items:
        raise LookupError('No news')
    for item in items:
        flash(data,item)


def prices(data,today):
    from commodity_data import nbs_recent
    found=False
    for period,(values,url) in nbs_recent(today).items():
        for product,price in values.items():
            if product.startswith('cycle:'):
                nbs(data,product[6:],period,price,url)
                found=True
    if not found:
        raise LookupError('No NBS prices')


def refresh(data, sector, backfill, run):
    today=datetime.now(TZ).date()
    for name,(code,*_) in OUTPUT_TABLES.items():
        if sector in (None,name):
            run(name+'月产量',lambda:production(data,name,soup_at('https://s.askci.com/data/industry/'+code+'/'),today))
    if sector in (None,'原奶'):
        run('河南省奶业协会',lambda:dairy_index(data,'https://www.hnnyxh.com/index/lists/id/25.htm','生鲜乳平均价格'))
        run('集贸市场转载',lambda:dairy_index(data,'https://www.jbzyw.com/lists/204','畜产品和饲料集贸市场价格'))
    if sector in (None,'光伏'):
        run('InfoLink',lambda:infolink(data))
    if sector in (None,'纯碱','浮法玻璃','光伏','生猪'):
        run('东亚期货',lambda:ea_reports(data,sector,14 if backfill else 4))
    if sector in (None,'浮法玻璃','造纸','光伏','水泥'):
        run('国家统计局',lambda:prices(data,today))
    if sector in (None,'生猪','原奶'):
        run('国信证券',lambda:agriculture(data))
    if sector in (None,'浮法玻璃'):
        run('长江期货',lambda:glass(data))
    for name,q,org in [('造纸','轻工制造行业','华安证券'),('白酒','食品饮料行业周报','申银万国'),
                       ('原奶','食品饮料行业周报','中银国际证券'),
                       ('原奶','奶牛','华泰证券'),('原奶','食品饮料行业周报','中信建投'),
                       ('生猪','农林牧渔周报','天风证券'),('生猪','农林牧渔行业周报','开源证券'),
                       ('生猪','农林牧渔行业周报','华源证券')]:
        if sector in (None,name):
            run(org,lambda:sina(data,q,org))
    for name,q in [('光伏','光伏组件产能利用率'),('生猪','自繁自养利润')]:
        if sector in (None,name):
            run(q,lambda:flashes(data,q,today))

