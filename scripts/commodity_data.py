"""Persistent commodity history. Add instruments in commodities-config.json."""
import calendar
import csv
import io
import json
import math
import re
import time
import zipfile
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin

import requests

ROOT = Path(__file__).resolve().parents[1]
TZ = timezone(timedelta(hours=8))
HISUGAR_REPORT = 'https://www.hisugar.com/home/articleContent?id='


def write(path, data):
    content = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n'
    if 'rows' in data:
        # One observation per line lets Git store small daily changes efficiently.
        content = content.replace('],[' , '],\n[')
    if path.exists() and path.read_text(encoding='utf-8') == content:
        return
    tmp = path.with_suffix('.tmp')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(path)


def request(url, **kwargs):
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=(10, 40), **kwargs)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


NBS_URL = 'https://www.stats.gov.cn/sj/zxfb/'
NBS_PRODUCTS = {
    **{(name,'吨'):'cycle:'+name for name in ('普通硅酸盐水泥（P.O42.5散装）','浮法平板玻璃（5/6mm）','纸浆（进口针叶浆）','瓦楞纸（AA级120g）')},
    ('多晶硅（致密料）','千克'): 'cycle:多晶硅（致密料）',
    ('生猪（外三元）', '千克'): 'hog_crossbred_nbs',
    ('山西优混（5500大卡）', '吨'): 'thermal_coal_nbs',
}


def nbs_day(title):
    if '流通领域重要生产资料' not in title:
        return None
    match = re.search(r'(20\d\d)年(\d+)月(上旬|中旬|下旬|21|11|1)', title)
    if not match:
        return None
    year, month = map(int, match.groups()[:2])
    period = match[3]
    day = 10 if period in ('上旬', '1') else 20 if period in ('中旬', '11') else calendar.monthrange(year, month)[1]
    return date(year, month, day).isoformat()


def nbs_prices(html):
    from bs4 import BeautifulSoup
    prices = {}
    for row in BeautifulSoup(html, 'html.parser').select('tr'):
        cells = [''.join(c.stripped_strings).replace(' ', '') for c in row.find_all('td')]
        key = NBS_PRODUCTS.get(tuple(cells[:2]))
        if key and len(cells) >= 3 and re.fullmatch(r'\d+(?:\.\d+)?', cells[2]):
            price = float(cells[2])
            if key in prices and prices[key] != price:
                raise ValueError('Conflicting NBS table values')
            prices[key] = price
    return prices


def nbs_reports(today, read):
    from bs4 import BeautifulSoup
    links = {}
    for page in ('index.html', 'index_1.html'):
        soup = BeautifulSoup(read(NBS_URL + page, 'a[href*="t20"]'), 'html.parser')
        for a in soup.select('a[href]'):
            day = nbs_day(a.get_text(strip=True))
            url = urljoin(NBS_URL, a['href'])
            if day and day <= today.isoformat() and url.startswith(NBS_URL):
                links[day] = url
        if len(links) >= 2:
            break
    if not links:
        raise ValueError('No NBS releases available')
    data = {}
    for day in sorted(links, reverse=True)[:3]:
        time.sleep(1)
        prices = nbs_prices(read(links[day], 'table tr td'))
        if not prices:
            raise ValueError('Missing NBS price table ' + day)
        data[day] = (prices, links[day])
    return data


@lru_cache(maxsize=1)
def nbs_recent(today):
    try:
        return nbs_reports(today, lambda url, selector: request(url).content.decode('utf-8'))
    except (ValueError, requests.RequestException):
        # Some official releases need JavaScript to render the public table.
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome')
            page = browser.new_page()

            def read(url, selector):
                page.goto(url, wait_until='domcontentloaded', timeout=20000)
                page.wait_for_selector(selector, state='attached', timeout=12000)
                return page.content()

            return nbs_reports(today, read)


def fetch(item):
    if item['source'] == 'cctd_q5500':
        raw = request('https://www.cctd.com.cn/Echarts/data/HBHCKJ.php').json()
        return [[entry['name'], float(entry['age'])] for entry in raw]
    if item['source'] == 'zhuwang_hog':
        response = requests.post('https://xt.yangzhu.vip/data/getzhujiahitsdata',
                                 params={'ptype': '1', 'areano': '-1', 'datetype': '0'}, timeout=(10, 40))
        response.raise_for_status()
        return [[entry['pricedate'], float(entry['pigprice'])] for entry in response.json()['data']]
    if item['source'] == 'mysteel_aus_coal':
        return australian_coal_quotes(item['symbol'])
    if item['source'] in ('umicore', 'umicore_usd'):
        today = datetime.now(TZ).date()
        quote_type = 'AMUS' if item['source'] == 'umicore_usd' else 'DGVV'
        parser = umicore_usd_rows if item['source'] == 'umicore_usd' else umicore_rows
        url = f"https://pmm.umicore.com/en/api/chart/export/csv/{item['symbol']}/2006-01-02/{today.isoformat()}/{quote_type}/"
        r = request(url)
        # The CSV is UTF-8, but its application/csv response has no charset.
        # requests' platform-dependent guessing can corrupt the euro unit symbol.
        try:
            return parser(r.content.decode('utf-8-sig'))
        except ValueError:
            print('Umicore export retry:', item['symbol'], repr(r.content[:180]), flush=True)
            # Follow the site's current export link in the same public session.
            # This also picks up the price-type code offered to that visitor.
            with requests.Session() as session:
                session.headers.update({'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'en'})
                page = session.get(item['source_url'], timeout=(10, 40))
                page.raise_for_status()
                match = re.search(r'href="([^"]*/api/chart/export/csv/' + re.escape(item['symbol']) + r'/[^\"]+)"', page.text)
                if not match:
                    raise ValueError('Supplier page has no public CSV export link')
                export = urljoin(item['source_url'], match.group(1))
                if not export.rstrip('/').endswith('/' + quote_type):
                    raise ValueError('Supplier region offers a different quotation basis')
                export = re.sub(r'/\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}/', '/2006-01-02/' + today.isoformat() + '/', export)
                print('Umicore page export:', export, flush=True)
                r = session.get(export, headers={'Referer': item['source_url']}, timeout=(10, 40))
                r.raise_for_status()
                return parser(r.content.decode('utf-8-sig'))
    if item['source'] == 'sina_global':
        r = request('https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_commodity=/GlobalFuturesService.getGlobalFuturesDailyKLine', params={'symbol': item['symbol'], 'source': 'web'})
        raw = json.loads(r.text[r.text.index('['):r.text.rindex(']') + 1])
        return global_rows(raw, datetime.now(TZ).date())
    if item['source'] == 'sina':
        r = request('https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_commodity=/InnerFuturesNewService.getDailyKLine', params={'symbol': item['symbol']})
        raw = json.loads(r.text[r.text.index('(') + 1:r.text.rindex(')')])
        rows = [[x['d'], float(x['c']), *[float(x[k]) if x.get(k) is not None else None for k in ('o', 'h', 'l', 'v', 'p', 's')]] for x in raw]
        for row in rows:
            if row[7] == 0:
                row[7] = None
        return rows
    if item['source'] == 'nxin':
        raw = request('https://hqb.nxin.com/pigindex/getPigIndexChart.shtml', params={'regionId': '0'}).json()['data']
        return [[datetime.fromtimestamp(x[0] / 1000, TZ).date().isoformat(), float(x[6])] for x in raw]
    raise ValueError('Unknown source')


def parse_australian_coal_quote(text, symbol):
    if '澳大利亚远期炼焦煤市场' not in text:
        return None
    pattern = re.compile(r'(?<![A-Za-z])' + re.escape(symbol)
                         + r'[（(][^；;。]*?报价(?:约)?在\s*'
                         + r'(?:FOB\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*FOB)\s*(?:美金|美元)/吨')
    match = pattern.search(text)
    return float(match[1] or match[2]) if match else None


def australian_coal_quotes(symbol):
    from bs4 import BeautifulSoup

    today = datetime.now(TZ).date()
    quotes = {}
    try:
        for published, text in australian_coal_search(today):
            price = parse_australian_coal_quote(text, symbol)
            if price is not None:
                quotes[published[:10]] = price
        if quotes:
            return sorted([day, value] for day, value in quotes.items())
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        print('Australian coal search unavailable:', str(exc)[:120], flush=True)

    # The public market notes are also listed on the commodity news page.
    url = 'https://list1.m.mysteel.com/zhishi/lianjiaomeiyuanqi.html'
    page = BeautifulSoup(request(url).content, 'html.parser')
    for block in page.select('dd'):
        day = block.select_one('.kx-date')
        body = block.select_one('.kx-p')
        if day is None or body is None:
            continue
        price = parse_australian_coal_quote(body.get_text('', strip=True), symbol)
        if price is not None:
            quotes.setdefault(date.fromisoformat(day.get_text(strip=True)).isoformat(), price)
    if not quotes:
        raise ValueError('No public Australian FOB grade quotations found')
    return sorted([day, value] for day, value in quotes.items())


@lru_cache(maxsize=1)
def australian_coal_search(today):
    """Use the public market-news search, including its ordinary pagination."""
    url = 'https://search.mysteel.com/searchapi/search/searchFlashNews'
    params = {
        'query': '澳大利亚远期炼焦煤市场', 'breedId': '', 'platform': 'msite',
        'startTime': (today - timedelta(days=31)).isoformat() + ' 00:00:00',
        'endTime': (today + timedelta(days=1)).isoformat() + ' 00:00:00',
        'pageSize': 10, 'sortType': 2,
    }
    headers = {'token': '-1', 'Origin': 'https://m.mysteel.com', 'Referer': 'https://m.mysteel.com/'}
    reports = {}
    for page in range(1, 9):
        response = requests.post(url, json={**params, 'pageNo': page}, headers=headers, timeout=(10, 15))
        response.raise_for_status()
        data = response.json()
        if data.get('resultCode') != 0 or not isinstance(data.get('dataList'), list):
            raise ValueError('Unexpected public coal search response')
        for report in data['dataList']:
            reports[report['id']] = (report['publishTime'], report['content'])
        if page * params['pageSize'] >= data['total'] or not data['dataList']:
            break
        time.sleep(1)
    return sorted(reports.values())


def molasses_observation(text, published):
    month = r'(?:(20\d{2})年)?(?<!\d)(1[0-2]|[1-9])月'
    product = r'广西(?:甘蔗)?糖蜜'
    price = r'(?:成交|交易)(?:加权均价|均价|价格指数)(?:为|达|[:：])?\s*(\d+(?:\.\d+)?)\s*元[/／]吨'
    platform = r'泛糖(?:科技)?副产品销售平台'
    if not re.search(platform, text):
        return None
    preceding = month + r'[，,]?\s*(?:' + platform + r'(?:交易的|的)?\s*)?'
    for pattern in (preceding + product, product + month, r'广西' + month + r'(?:甘蔗)?糖蜜'):
        for match in re.finditer(pattern + price, text):
            year, month_number, value = match.groups()
            month_number = int(month_number)
            year = int(year) if year else published.year - (month_number > published.month)
            age = (published.year - year) * 12 + published.month - month_number
            if age in (1, 2):
                day = date(year, month_number, calendar.monthrange(year, month_number)[1])
                return day.isoformat(), float(value)
    return None


def update_molasses(existing, today):
    from bs4 import BeautifulSoup

    sources = existing.get('sources', {}).copy()
    approximate = set(existing.get('approximate_dates', []))
    cutoff = today - timedelta(days=180)
    reports = {}
    for keyword in ('泛糖蜜报', '广西糖蜜', '甘蔗糖蜜'):
        payload = request('https://www.hisugar.com/home/searchCatetoryAndArticle',
                          params={'keyWord': keyword}).json()
        groups = payload.get('data')
        if payload.get('code') != 0 or not isinstance(groups, list):
            raise ValueError('Unexpected Hisugar report search response')
        for group in groups:
            for article in group.get('list') or []:
                if not article.get('publishTime') or '乙醇' in (article.get('title') or ''):
                    continue
                article_id = str(article['id'])
                published = date.fromisoformat(article['publishTime'][:10])
                if re.fullmatch(r'\d{22}', article_id) and cutoff <= published <= today:
                    reports[article_id] = published
    observations = {row[0]: row for row in existing['rows']}
    archived_reports = set(sources.values())
    for article_id, published in sorted(reports.items(), key=lambda pair: (pair[1], pair[0])):
        url = HISUGAR_REPORT + article_id
        if url in archived_reports:
            continue
        page = BeautifulSoup(request(url).content.decode('utf-8-sig'), 'html.parser')
        for paragraph in page.find_all('p'):
            observation = molasses_observation(paragraph.get_text('', strip=True), published)
            if observation:
                day, price = observation
                if day not in sources or day in approximate or url > sources[day]:
                    observations[day] = [day, price]
                    sources[day] = url
                    approximate.discard(day)
    return merge(existing['rows'], list(observations.values()), today), {
        'sources': sources, 'approximate_dates': sorted(approximate),
    }


def umicore_rows(text):
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')), delimiter=';')
    header = next(reader, [])
    if header != ['Date', '€ / kg']:
        raise ValueError('Unexpected Umicore currency/unit or response schema: ' + repr(header)[:100])
    rows = []
    for row in reader:
        if not row or not any(row):
            continue
        if len(row) != 2:
            raise ValueError('Invalid Umicore observation')
        day = date.fromisoformat(row[0]).isoformat()
        price = float(row[1].replace(',', '')) / 1000
        rows.append([day, round(price, 6)])
    return rows


def umicore_usd_rows(text):
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')), delimiter=';')
    header = next(reader, [])
    if header != ['Date', '$ / toz']:
        raise ValueError('Unexpected native USD quotation unit: ' + repr(header)[:100])
    rows = []
    for row in reader:
        if not row or not any(row):
            continue
        if len(row) != 2:
            raise ValueError('Invalid native USD observation')
        rows.append([date.fromisoformat(row[0]).isoformat(), float(row[1].replace(',', ''))])
    if len(rows) < 200:
        raise ValueError('Native USD history is unexpectedly short')
    return rows


def fetch_usd_rates(today):
    response = request('https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip')
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        name = next(n for n in archive.namelist() if n.endswith('.csv'))
        reader = csv.DictReader(io.StringIO(archive.read(name).decode('utf-8-sig')))
        rows = []
        for raw in reader:
            row = {k.strip(): v.strip() for k, v in raw.items() if k}
            day = date.fromisoformat(row['Date'])
            rate = float(row['USD'])
            if not math.isfinite(rate) or rate <= 0:
                raise ValueError('Invalid ECB USD rate')
            if day <= today:
                rows.append([day.isoformat(), rate])
    rows.sort()
    if not rows or (today - date.fromisoformat(rows[-1][0])).days > 7:
        raise ValueError('ECB exchange-rate feed is stale')
    path = ROOT / 'data/commodity_fx_eurusd_archive.json'
    old = json.loads(path.read_text(encoding='utf-8'))['rows'] if path.exists() else []
    rows = merge(old, rows, today)
    write(path, {'source': 'ECB', 'fields': ['date', 'USD_per_EUR'], 'rows': rows})
    return rows


def convert_usd(euro_rows, rates):
    dates = [r[0] for r in rates]
    converted = []
    last_fx = None
    for day, price in euro_rows:
        index = bisect_right(dates, day) - 1
        if index < 0:
            raise ValueError('Missing historical FX rate')
        fx_day, rate = rates[index]
        if (date.fromisoformat(day) - date.fromisoformat(fx_day)).days > 7:
            raise ValueError('Historical FX gap exceeds 7 days')
        converted.append([day, round(price * rate, 8)])
        last_fx = {'date': fx_day, 'usd_per_eur': rate}
    return converted, last_fx


def global_rows(raw, today):
    # The foreign feed also returns an unfinished current-day candle.
    # At the 18:00 Beijing update, only previous calendar dates are completed.
    rows = []
    for x in raw:
        if date.fromisoformat(x['date']) >= today:
            continue
        row = [x['date'], float(x['close'])]
        row.extend(float(x[k]) if x.get(k) not in (None, '') else None for k in ('open', 'high', 'low', 'volume', 'position', 'settlement'))
        if row[7] == 0:
            row[7] = None
        rows.append(row)
    return rows


def merge(old, incoming, today, allow_nonpositive=False):
    if not incoming:
        raise ValueError('Empty response')
    values = {}
    for row in incoming:
        day = date.fromisoformat(row[0])
        if day > today or not math.isfinite(row[1]) or (row[1] <= 0 and not allow_nonpositive):
            raise ValueError('Invalid date or price')
        if any(v is not None and not math.isfinite(v) for v in row[1:]):
            raise ValueError('Non-finite value')
        values[row[0]] = row
    if old and max(values) < old[-1][0]:
        raise ValueError('Source moved backwards')
    # A truncated response must never delete earlier observations.
    return sorted({**{r[0]: r for r in old}, **values}.values(), key=lambda r: r[0])


def years_before(day, years):
    year = day.year - years
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def statistics(rows, item, today, approximate_dates=()):
    count = len(rows)
    first_date = rows[0][0]
    excluded = set(approximate_dates)
    rows = [row for row in rows if row[0] not in excluded]
    latest = date.fromisoformat(rows[-1][0])
    current = rows[-1][1]
    stale = (today - latest).days > item['stale_days']
    result = {}
    for years in (1, 5, 10):
        cutoff = years_before(latest, years).isoformat()
        window = [r for r in rows if r[0] >= cutoff]
        prices = [r[1] for r in window]
        # Require chronological coverage, sample density and no large interior hole.
        dates = [date.fromisoformat(r[0]) for r in window]
        max_gap = max(((b - a).days for a, b in zip(dates, dates[1:])), default=0)
        complete = rows[0][0] <= cutoff and len(prices) >= years * item['min_samples_year'] and max_gap <= item['max_gap_days']
        lo, hi = min(prices), max(prices)
        rank = 100 * (sum(p < current for p in prices) + .5 * sum(p == current for p in prices)) / len(prices)
        result[str(years)] = {'percentile': rank if complete else None, 'complete': complete,
                              'samples': len(prices), 'from': window[0][0], 'min': lo, 'max': hi,
                              'position': 100 * (current - lo) / (hi - lo) if complete and hi > lo else None}
    return {'latest_date': rows[-1][0], 'price': current, 'first_date': first_date, 'count': count,
            'stale': stale, 'windows': result,
            'attention': not stale and all(x['complete'] and x['percentile'] <= 10 for x in result.values())}


def main():
    config = json.loads((ROOT / 'commodities-config.json').read_text(encoding='utf-8'))
    today = datetime.now(TZ).date()
    summaries = []
    rates, fx_error = None, None
    if any(x.get('currency') == 'USD' and x['source'] == 'umicore' for x in config['items']):
        try:
            rates = fetch_usd_rates(today)
        except Exception as exc:
            fx_error = str(exc)
    for item in config['items']:
        path = ROOT / 'data' / ('commodity_' + item['id'] + '.json')
        existing = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'rows': []}
        error = None
        native_migration = item['source'] == 'umicore_usd' and existing.get('source') == 'umicore'
        try:
            if existing.get('source', item['source']) != item['source'] and not native_migration:
                raise ValueError('Source change requires a new instrument id')
            metadata = {}
            if item['source'] == 'umicore' and item.get('currency') == 'USD':
                if fx_error:
                    raise ValueError('ECB FX unavailable: ' + fx_error)
                raw_path = ROOT / 'data' / ('commodity_' + item['id'] + '_eur_archive.json')
                if raw_path.exists():
                    old_raw = json.loads(raw_path.read_text(encoding='utf-8'))['rows']
                elif existing.get('currency', 'EUR') == 'EUR':
                    old_raw = existing['rows']
                else:
                    raise ValueError('Missing original EUR archive; refusing to mix currencies')
                euro_rows = merge(old_raw, fetch(item), today)
                rows, last_fx = convert_usd(euro_rows, rates)
                write(raw_path, {'currency': 'EUR', 'unit': 'EUR/g', 'rows': euro_rows})
                metadata = {'currency': 'USD', 'fx': last_fx}
            elif item['source'] == 'nbs_tenday':
                reports = nbs_recent(today)
                incoming = [[day, values[item['id']]] for day, (values, _) in reports.items() if item['id'] in values]
                rows = merge(existing['rows'], incoming, today)
                metadata['sources'] = {**existing.get('sources', {}), **{d: reports[d][1] for d, _ in incoming}}
            elif item['source'] == 'hisugar_molasses':
                rows, metadata = update_molasses(existing, today)
            else:
                rows = merge([] if native_migration else existing['rows'], fetch(item), today, item.get('allow_nonpositive', False))
                if native_migration:
                    write(ROOT / 'data' / ('commodity_' + item['id'] + '_converted_usd_archive.json'), existing)
                if item['source'] == 'umicore_usd':
                    metadata = {'currency': 'USD', 'unit': 'USD/troy_oz', 'quote_type': 'AMUS'}
            existing = {'id': item['id'], 'source': item['source'], 'fields': ['date', 'price', 'open', 'high', 'low', 'volume', 'open_interest', 'settlement'] if item['source'] in ('sina', 'sina_global') else ['date', 'price'], 'rows': rows, **metadata}
            write(path, existing)
        except Exception as exc:
            error = type(exc).__name__ + ': ' + str(exc)[:180]
            print(item['id'], 'retaining history:', error, flush=True)
            if item.get('currency') == 'USD' and item['source'] == 'umicore' and existing.get('currency') != 'USD':
                existing = {'rows': []}  # Never label unconverted EUR as USD.
            if native_migration:
                existing = {'rows': []}  # Never label old USD/g history as native USD/oz.
        if existing['rows']:
            summary = {**item, **statistics(existing['rows'], item, today, existing.get('approximate_dates', [])), 'error': error}
            if existing.get('fx'):
                summary['fx'] = existing['fx']
            if error:
                summary['attention'] = False
            summaries.append(summary)
            print(item['id'], summary['count'], summary['latest_date'], 'attention=', summary['attention'], flush=True)
        else:
            summaries.append({**item, 'error': error, 'count': 0, 'attention': False})
        time.sleep(1)
    write(ROOT / 'data/commodities.json', {'checked_at': datetime.now(TZ).isoformat(timespec='seconds'), 'items': summaries})
    if any(not x['count'] for x in summaries):
        raise SystemExit('One or more instruments have no history')


if __name__ == '__main__':
    main()
