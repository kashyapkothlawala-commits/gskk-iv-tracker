"""Shared BSE helpers: session, F&O symbol <-> BSE scrip code map, result announcements, forthcoming results.

BSE's public JSON API (api.bseindia.com) needs a browser User-Agent plus Referer/Origin of www.bseindia.com.
The map is cached in data/bse_map.csv (symbol,code,bse_id,name). If a script is matched wrongly,
fix its row in that file: rows with source=manual are never overwritten.
"""
import csv, datetime as dt, io, os, re, time
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = os.path.join(ROOT, 'data', 'bse_map.csv')
API = 'https://api.bseindia.com/BseIndiaAPI/api/'
PDF = 'https://www.bseindia.com/xml-data/corpfiling/AttachLive/'
H = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
     'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9',
     'Referer': 'https://www.bseindia.com/', 'Origin': 'https://www.bseindia.com'}


def session():
    s = requests.Session()
    s.headers.update(H)
    return s


def get(s, path, **params):
    r = None
    for i in range(3):
        try:
            r = s.get(API + path, params=params, timeout=40)
            if r.status_code == 200 and r.text.strip()[:1] in '[{':
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(2 + 2 * i)
    print('bse failed', path, r.status_code if r is not None else '-')
    return None


def pdate(v):
    v = (v or '').strip()
    for fmt, n in (('%Y-%m-%dT%H:%M:%S', 19), ('%Y-%m-%d', 10), ('%d %b %Y', 11), ('%d-%b-%Y', 11), ('%d/%m/%Y', 10), ('%d-%m-%Y', 10)):
        try:
            return dt.datetime.strptime(v[:n], fmt)
        except ValueError:
            pass
    return None


def norm(name):
    n = (name or '').lower().replace('&', ' and ')
    n = re.sub(r'\b(limited|ltd|the|india|co|company|corporation|corp)\b', ' ', n)
    return re.sub(r'[^a-z0-9]', '', n)


def fo_names():
    with open(os.path.join(ROOT, 'data', 'fo_names.csv')) as f:
        return {r['symbol'].strip().upper(): (r.get('name') or '').strip() for r in csv.DictReader(f)}


def load_map():
    """F&O symbol -> {code, bse_id, name, source}"""
    if not os.path.exists(MAP):
        return {}
    with open(MAP) as f:
        return {r['symbol']: r for r in csv.DictReader(f)}


def code_to_symbol(m=None):
    m = m if m is not None else load_map()
    return {r['code']: s for s, r in m.items() if r.get('code')}


def nse_isins():
    """NSE symbol -> ISIN from the NSE equity list (needs the NSE home-page cookie)"""
    try:
        s = requests.Session()
        s.headers.update({'User-Agent': H['User-Agent']})
        s.get('https://www.nseindia.com/', timeout=30)
        r = s.get('https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv', timeout=40)
        if r.status_code == 200:
            return {row['SYMBOL'].strip(): (row.get(' ISIN NUMBER') or row.get('ISIN NUMBER') or '').strip()
                    for row in csv.DictReader(io.StringIO(r.text))}
    except requests.RequestException:
        pass
    return {}


def refresh_map(s):
    """match every F&O symbol to its BSE scrip: same ISIN, else same scrip id, else same company name"""
    fo, old = fo_names(), load_map()
    lst = get(s, 'ListofScripData/w', Group='', Scripcode='', industry='', segment='Equity', status='Active') or []
    if not lst:
        print('bse map: scrip list not available, keeping cache', len(old))
        return old
    by_isin = {(x.get('ISIN_NUMBER') or '').strip(): x for x in lst}
    by_id = {(x.get('scrip_id') or '').strip().upper(): x for x in lst}
    by_name = {}
    for x in lst:
        by_name.setdefault(norm(x.get('Issuer_Name') or x.get('Scrip_Name')), x)
    isin = nse_isins()
    out = {}
    for sym, name in sorted(fo.items()):
        if old.get(sym, {}).get('source') == 'manual':
            out[sym] = old[sym]
            continue
        x, how = by_isin.get(isin.get(sym, '-')), 'isin'
        if not x:
            x, how = by_id.get(sym), 'id'
        if not x and name:
            x, how = by_name.get(norm(name)), 'name'
        if x:
            out[sym] = {'symbol': sym, 'code': str(x.get('SCRIP_CD', '')).strip(), 'bse_id': (x.get('scrip_id') or '').strip(),
                        'name': (x.get('Issuer_Name') or x.get('Scrip_Name') or '').strip(), 'source': how}
        elif sym in old:
            out[sym] = old[sym]
    with open(MAP, 'w', newline='') as f:
        w = csv.DictWriter(f, ['symbol', 'code', 'bse_id', 'name', 'source'])
        w.writeheader()
        for sym in sorted(out):
            w.writerow({k: out[sym].get(k, '') for k in w.fieldnames})
    print('bse map: %d of %d F&O scripts (index symbols have no BSE scrip)' % (len(out), len(fo)))
    return out


def forthcoming(s):
    """[(bse code, bse id, meeting date)] of results BSE lists as forthcoming"""
    out = []
    for x in get(s, 'Corpforthresults/w') or []:
        d = pdate(x.get('meeting_date') or x.get('Meeting_Date') or '')
        if d:
            out.append((str(x.get('scrip_Code') or x.get('scrip_code') or '').strip(), (x.get('short_name') or '').strip().upper(), d.date()))
    return out


def announcements(s, day_from, day_to, cat='Result', max_pages=60, scrip=''):
    """BSE corporate announcements of one category between two dates (inclusive), newest first.
    scrip = one BSE scrip code (all companies when empty)"""
    out = []
    for page in range(1, max_pages + 1):
        d = get(s, 'AnnSubCategoryGetData/w', pageno=page, strCat=cat, strPrevDate=day_from.strftime('%Y%m%d'),
                strScrip=scrip, strSearch='P', strToDate=day_to.strftime('%Y%m%d'), strType='C', subcategory=-1)
        rows = (d or {}).get('Table') or []
        for x in rows:
            t = pdate(x.get('NEWS_DT') or x.get('DT_TM') or '')
            out.append({'id': str(x.get('NEWSID') or ''), 'code': str(x.get('SCRIP_CD') or '').strip(), 'name': (x.get('SLONGNAME') or '').strip(),
                        'head': (x.get('HEADLINE') or x.get('NEWSSUB') or '').strip(), 'time': t,
                        'url': PDF + x['ATTACHMENTNAME'] if x.get('ATTACHMENTNAME') else ''})
        total = ((d or {}).get('Table1') or [{}])[0].get('ROWCNT')
        if not rows or (total and len(out) >= int(total)):
            break
        time.sleep(0.7)
    return out
