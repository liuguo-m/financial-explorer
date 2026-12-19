"""Daily public headline scan. Only editorial reviews can change a verification status."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup
from opencc import OpenCC

ROOT = Path(__file__).resolve().parents[1]
TZ = timezone(timedelta(hours=8))
CC = OpenCC('t2s')
TOPICS = {
    '楼市': '楼市|楼房|房贷|购房|住房|房地产|地产政策|限购|首付|房市|按揭|mortgage|housing|property',
    '货币金融': '降准|降息|利率|存准|逆回购|人民币汇率|外汇管制|存款准备金|LPR|rate cuts?|interest rate|reserve ratio|monetary policy|yuan fixing',
    '财政税收': '国债|政府债|专项债|地方债|化债|赤字|利息税|所得税|增值税|消费税|退税|财政|财政部|deficit|government bonds?|sovereign debt|fiscal|tax (?:cuts?|breaks?|rebates?)',
    '消费内需': '以旧换新|国补|消费券|促消费|提振消费|内需|消费补贴|刺激|trade-in|stimulus|boost consumption|domestic demand',
    '增长目标': '增长目标|经济目标|经济政策|增长率目标|GDP目标|growth target|gdp target|economic policy',
    '产业贸易': '出口管制|出口限制|出口配额|产能过剩|反内卷|产业补贴|加征关税|export controls?|export curbs|industrial subsidies',
    '资本市场': '印花税|平准基金|救市|稳市|融资融券|融券限制|熔断机制|stock market support|stabilization fund',
}
CHINA = r'中国|北京|人行|国务院|央行|发改委|中共|证监会|人民银行|大陆|京沪|上海|人民币|中方|\b(?:china|chinese|beijing|pboc)\b'
FOREIGN = r'^(?:美(?:国|方|联储|参院|财政部|拟)|日本|印度|欧盟|韩国|台湾|加拿大|澳洲|英国|川普|特朗普|港府)|美联储|美国财政部|特朗普|川普|美对华|日本央行|对中(?:国|方)加征|对华关税|美股|美债|高盛|摩根士丹利|联准会|美联储|(?:美国|日本|欧洲|英国|印度|台湾).{0,6}(?:央行|拟|考虑|计划)|\b(?:Trump|Fed|ECB|US|U\.S\.|Japan|India|EU|BOJ)\b'
CUE = r'据报|据悉|知情|消息人士|消息称|传出|传人行|传中国|传北京|拟|酝酿|研议|考虑|研究|可能|或将|有望|预计|预料|传将|料将|或(?:放宽|下调|降息|降准|推出|出台|上调|加码|收紧)|\b(?:weighs?|mulls?|plans?|considers?|eyes|sources|poised|may|likely|expected|set to|prepares?|could)\b'
BLOCK = r'见底|房价预测|股价|营利|辟谣|不实|否认|已宣布|正式实施|正式发布|落地|回应|已取消|已获批|同比|环比|业绩|营收|财报|^\w+\.\w+股|(?:\.HK|\.SZ|\.SH)\b|denies|dismisses|profits?'
OUTLETS = {
    'hkej.com':'信报',
    'reuters.com':'路透社', 'bloomberg.com':'彭博社', 'ft.com':'金融时报',
    'scmp.com':'南华早报', 'wsj.com':'华尔街日报', 'zaobao.com.sg':'联合早报',
    'nikkei.com':'日经', 'rfi.fr':'法广', 'dw.com':'德国之声', 'cna.com.tw':'中央社',
    'udn.com':'联合新闻网', 'hk01.com':'香港01', 'yahoo.com':'雅虎财经',
    'aastocks.com':'阿斯达克', 'cnyes.com':'钜亨网', 'bbc.com':'BBC',
}


def classify(title):
    def has(pattern):
        return re.search(pattern, title, re.I)
    if not has(CHINA) or not has(CUE) or has(FOREIGN) or has(BLOCK):
        return None
    return next((name for name, pattern in TOPICS.items() if has(pattern)), None)


def feeds():
    yield '彭博经济', 'https://feeds.bloomberg.com/economics/news.rss', '彭博社'
    yield '金融时报中国', 'https://www.ft.com/china?format=rss', '金融时报'
    yield '南华早报', 'https://www.scmp.com/rss/91/feed', '南华早报'
    yield '早报中国', 'https://www.zaobao.com.sg/news/china', '联合早报'
    yield '早报财经', 'https://www.zaobao.com.sg/finance/china', '联合早报'
    queries = [
        ('增长目标','TW',f'中國 {datetime.now(TZ).year+1} 成長目標'),
        ('央行预期','TW','中國 降準 降息 人行'),
        ('楼市政策','TW','中國 放寬 限購 房貸'),
        ('财政预期','TW','中國 財政赤字 國債 明年'),
        ('早报检索','CN','(中国 OR 北京) (据报 OR 拟 OR 考虑 OR 或将 OR 消息人士) (国债 OR 降息 OR 房地产 OR 税 OR 刺激 OR 补贴 OR 政策) site:zaobao.com.sg'),
        ('中文财政','TW','(中國 OR 北京 OR 人行) (據悉 OR 擬 OR 考慮 OR 彭博) (國債 OR 赤字 OR 退稅 OR 所得稅 OR 補貼)'),
        ('中文货币','TW','(中國 OR 北京 OR 人行) (據報 OR 路透 OR 彭博 OR 消息人士) (降準 OR 降息 OR 房貸 OR 房市 OR 利率)'),
        ('中文内需','CN','(中国 OR 北京) (据报 OR 传 OR 消息人士 OR 彭博) (刺激 OR 房贷 OR 赤字 OR 财政 OR 降准 OR 消费 OR 增长目标)'),
    ]
    for site in ('reuters.com','bloomberg.com','ft.com','scmp.com','wsj.com'):
        queries.append((OUTLETS[site]+'检索','US','(China OR Beijing OR PBOC) (considers OR weighs OR plans OR mulls OR sources OR expected) (stimulus OR bonds OR rates OR tax OR subsidies OR growth OR property OR mortgage) site:'+site))
    for name, region, q in queries:
        lang, edition = {'CN':('zh-CN','zh-Hans'),'TW':('zh-TW','zh-Hant'),'US':('en-US','en')}[region]
        yield name, 'https://news.google.com/rss/search?' + urlencode(dict(
            q=q+' when:60d', hl=lang, gl=region, ceid=region+':'+edition)), None


def outlet(url):
    host = urlsplit(url).hostname or ''
    return next((name for domain,name in OUTLETS.items() if host == domain or host.endswith('.'+domain)), None)


def parse(raw, url, fixed):
    if fixed == '联合早报':
        for link in BeautifulSoup(raw.decode('utf-8'), 'html.parser').select('a[href*="/story"]'):
            day = re.search(r'/story(\d{8})-', link['href'])
            title = link.get_text(strip=True)
            target = urljoin(url, link['href'])
            if day and title and outlet(target) == fixed:
                yield datetime.strptime(day[1], '%Y%m%d').date(), title, target, fixed
        return
    for item in ET.fromstring(raw).findall('.//item'):
        src = item.find('source')
        name = fixed or (outlet(src.get('url','')) if src is not None else None)
        title = item.findtext('title') or ''
        if not fixed and src is not None:
            title = title.removesuffix(' - '+(src.text or ''))
        try:
            day = parsedate_to_datetime(item.findtext('pubDate') or '').astimezone(TZ).date()
        except (ValueError, TypeError, OverflowError):
            continue
        if name:
            yield day, title, item.findtext('link') or '', name


def fetch(feed):
    label, url, fixed = feed
    try:
        response = requests.get(url, timeout=(6,15))
        response.raise_for_status()
        rows = list(parse(response.content, url, fixed))
        return label, rows, None if rows else '无可识别条目'
    except Exception as exc:
        return label, [], type(exc).__name__


def candidate(row, today):
    day, title, url, name = row
    if not 0 <= (today-day).days <= 60 or not 6 <= len(title) <= 240:
        return
    via = urlsplit(url).hostname == 'news.google.com'
    if not url.startswith('https://') or not (via or outlet(url)==name):
        return
    title = CC.convert(' '.join(title.split()))
    topic = classify(title)
    if not topic:
        return
    attributed = bool(re.search(r'知情|消息人士|据悉|据报|sources?\b',title,re.I))
    note = ''
    if not re.search(r'[\u4e00-\u9fff]',title):
        for pattern, label in [('rate cut','降息'),('mortgage','住房贷款政策调整'),
                               ('stimulus','经济刺激措施'),('growth target','经济增长目标'),
                               ('reserve ratio','存款准备金率调整'),('export control','出口管制调整'),
                               ('property|housing','房地产支持政策'),('subsid','补贴政策调整')]:
            if re.search(pattern,title,re.I):
                note = '中国政策前瞻 · '+label
                break
    return dict(day=str(day), title=title, topic=topic, media=name, url=url, via=via, note=note,
                kind='消息报道' if attributed else '媒体前瞻')


def merge(old, incoming, reviews, related):
    by_title = {}
    urls = {r['url'] for r in reviews}
    for x in old + incoming:
        if re.search(BLOCK,x['title'],re.I):
            continue
        if x['url'] in urls or x['title'] in {r.get('alias') for r in reviews}:
            continue
        group = next((r for r in reviews if r.get('match') and re.search(r['match'], x['title'], re.I)
                      and abs((date.fromisoformat(x['day'])-date.fromisoformat(r['day'])).days)<=2), None)
        if group:
            others = related.setdefault(group['url'], [])
            if group['media'] != x['media'] and not any(i['media']==x['media'] for i in others):
                others.append(x)
            continue
        if any(i['url']==x['url'] for i in by_title.values()):
            continue
        key = re.sub(r'[\W_]+','',x['title']).lower()
        if key in by_title and (x['via'] or not by_title[key]['via']):
            continue
        by_title[key] = x
    return sorted(by_title.values(),key=lambda x:x['day'],reverse=True)[:1500]


def write_snapshot(data, reviews):
    # file:// cannot fetch adjacent JSON in most browsers.
    content = json.dumps([data,reviews],ensure_ascii=False,separators=(',',':'))
    (ROOT/'data/policy_snapshot.js').write_text('window.policySnapshot='+content+';\n',encoding='utf8')


def main():
    now = datetime.now(TZ)
    path = ROOT/'data/policy.json'
    previous = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    reviews = json.loads((ROOT/'data/policy_reviews.json').read_text(encoding='utf8'))
    rows, status = [], {}
    with ThreadPoolExecutor(3) as pool:
        for label, results, error in pool.map(fetch,feeds()):
            status[label] = error or len(results)
            for result in results:
                item = candidate(result,now.date())
                if item:
                    rows.append(item)
    related = previous.get('related',{})
    items = merge(previous.get('items',[]),rows,reviews,related)
    checked = now.isoformat(timespec='minutes')
    data = dict(checked=checked, last_ok=checked if any(isinstance(n,int) for n in status.values())
                else previous.get('last_ok'), feeds=status, items=items, related=related)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    tmp.replace(path)
    write_snapshot(data,reviews)
    print(status,'retained:',len(items))


if __name__ == '__main__':
    main()
