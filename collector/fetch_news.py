"""Global markets, news headlines, F&O ban list and event calendar -> docs/data/news.json

Runs every 15 minutes in market hours (hourly otherwise, weekends too) from GitHub Actions.
Needs no login: Yahoo Finance charts, public RSS feeds and NSE public archives.
Every source is optional: if one fails, the rest still updates.
DRY_RUN=1 prints a summary and writes nothing.
"""
import csv
import datetime as dt
import email.utils
import html
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import quote

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alerts_lib import candle_traps, classify, match_symbols, name_aliases, risk_meter, NEWS_RULES  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'docs', 'data', 'news.json')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DRY_RUN = bool(os.environ.get('DRY_RUN'))
SHOW = os.environ.get('SHOW', '').strip().upper()   # testing: print what happens to headlines with this word
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept': '*/*', 'Accept-Language': 'en-IN,en;q=0.9'}
S = requests.Session()
S.headers.update(UA)

# key, Yahoo ticker, english name, gujarati name, group
MARKETS = [
    ('NIFTY', '^NSEI', 'Nifty 50', 'નિફ્ટી 50', 'in'),
    ('BANKNIFTY', '^NSEBANK', 'Bank Nifty', 'બેંક નિફ્ટી', 'in'),
    ('FINNIFTY', 'NIFTY_FIN_SERVICE.NS', 'Fin Nifty', 'ફિન નિફ્ટી', 'in'),
    ('MIDCPNIFTY', ('NIFTY_MID_SELECT.NS', '^NSEMDCP50', 'NIFTY_MIDCAP_SELECT.NS', '^CNXMIDSEL'), 'Midcap Select', 'મિડકેપ સિલેક્ટ', 'in'),
    ('SENSEX', '^BSESN', 'Sensex (BSE)', 'સેન્સેક્સ (BSE)', 'in'),
    ('BANKEX', ('BSE-BANK.BO', 'BSE-BANKEX.BO', '^BSEBANK', 'BANKEX.BO'), 'Bankex (BSE)', 'બેંકેક્સ (BSE)', 'in'),
    ('INDIAVIX', '^INDIAVIX', 'India VIX', 'ઇન્ડિયા VIX', 'in'),
    ('USDINR', 'INR=X', 'USD/INR', 'ડોલર/રૂપિયો', 'fx'),
    ('SPX', '^GSPC', 'S&P 500 (US)', 'S&P 500 (US)', 'us'),
    ('NDX', '^IXIC', 'Nasdaq (US)', 'નાસ્ડેક (US)', 'us'),
    ('DOW', '^DJI', 'Dow Jones (US)', 'ડાઉ જોન્સ (US)', 'us'),
    ('ESF', 'ES=F', 'S&P futures (live)', 'S&P ફ્યુચર (લાઇવ)', 'us'),
    ('VIX', '^VIX', 'US VIX (fear index)', 'US VIX (ડર ઇન્ડેક્સ)', 'us'),
    ('US10Y', '^TNX', 'US 10Y yield', 'US 10 વર્ષ યીલ્ડ', 'us'),
    ('NIKKEI', '^N225', 'Nikkei (Japan)', 'નિક્કેઈ (જાપાન)', 'asia'),
    ('HSI', '^HSI', 'Hang Seng (HK)', 'હેંગ સેંગ (HK)', 'asia'),
    ('SSE', '000001.SS', 'Shanghai (China)', 'શાંઘાઈ (ચીન)', 'asia'),
    ('KOSPI', '^KS11', 'Kospi (Korea)', 'કોસ્પી (કોરિયા)', 'asia'),
    ('DAX', '^GDAXI', 'DAX (Germany)', 'DAX (જર્મની)', 'eu'),
    ('FTSE', '^FTSE', 'FTSE (UK)', 'FTSE (UK)', 'eu'),
    ('BRENT', 'BZ=F', 'Brent crude', 'બ્રેન્ટ ક્રૂડ', 'cmd'),
    ('GOLD', 'GC=F', 'Gold', 'સોનું', 'cmd'),
    ('DXY', 'DX-Y.NYB', 'Dollar index', 'ડોલર ઇન્ડેક્સ', 'fx'),
    ('BTC', 'BTC-USD', 'Bitcoin', 'બિટકોઇન', 'cmd'),
]
INDEXES = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX']

GN = 'https://news.google.com/rss/search?q=%s&hl=en-IN&gl=IN&ceid=IN:en'
FEEDS = [
    ('ET Markets', 'https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms'),
    ('ET Stocks', 'https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms'),
    ('Moneycontrol', 'https://www.moneycontrol.com/rss/marketreports.xml'),
    ('Moneycontrol', 'https://www.moneycontrol.com/rss/buzzingstocks.xml'),
    ('Moneycontrol', 'https://www.moneycontrol.com/rss/latestnews.xml'),
    ('Mint', 'https://www.livemint.com/rss/markets'),
    ('Business Standard', 'https://www.business-standard.com/rss/markets-106.rss'),
    ('Google News', GN % quote('sensex OR nifty when:1d')),
    ('Google News', GN % quote('stock market india when:1d')),
    ('Google News', GN % quote('shares fall OR shares plunge OR shares surge NSE when:1d')),
    ('Google News', GN % quote('"same store sales" OR SSSG OR "business update" OR "quarterly update" shares when:1d')),
    ('Google News', GN % quote('"BSE Ltd" OR "BSE shares" OR ADTO OR "derivatives turnover" OR "premium turnover" OR "options turnover" when:1d')),
    ('Google News', GN % quote('SEBI OR RBI when:2d')),
    ('Google News', GN % quote('war OR missile OR attack OR sanctions OR tariff when:1d')),
    ('Google News', GN % quote('Federal Reserve OR Wall Street OR crude oil when:1d')),
]


def get(url, **kw):
    for i in range(3):
        try:
            r = S.get(url, timeout=25, **kw)
            if r.status_code == 200:
                return r
            if r.status_code in (401, 403, 404):
                return None
        except requests.RequestException:
            pass
        time.sleep(1.5 * (i + 1))
    return None


# ---------------------------------------------------------------- markets

def yahoo(ticker):
    r = get('https://query1.finance.yahoo.com/v8/finance/chart/%s' % quote(ticker), params={'range': '6mo', 'interval': '1d'})
    if not r:
        r = get('https://query2.finance.yahoo.com/v8/finance/chart/%s' % quote(ticker), params={'range': '6mo', 'interval': '1d'})
    if not r:
        return None
    try:
        res = r.json()['chart']['result'][0]
        q = res['indicators']['quote'][0]
        rows = []
        for i, t in enumerate(res['timestamp']):
            o, h, l, c, v = (q[k][i] for k in ('open', 'high', 'low', 'close', 'volume'))
            if None in (o, h, l, c):
                continue
            d = dt.datetime.fromtimestamp(t, IST).date().isoformat()
            if rows and rows[-1][0] == d:
                rows.pop()
            rows.append([d, round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v or 0)])
        meta = res.get('meta', {})
        if meta.get('regularMarketPrice') and rows:
            rows[-1][4] = round(meta['regularMarketPrice'], 2)
        return {'rows': rows, 'time': meta.get('regularMarketTime')}
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def markets():
    out, candles = [], {}
    for key, tk, en, gu, grp in MARKETS:
        for t1 in (tk if isinstance(tk, tuple) else (tk,)):
            y = yahoo(t1)
            time.sleep(0.3)
            if y and len(y['rows']) >= 2:
                break
        if not y or len(y['rows']) < 2:
            print('market: no data', key)
            continue
        rows = y['rows']
        c, pc = rows[-1][4], rows[-2][4]
        ch = (c / pc - 1) * 100 if pc else None
        if key == 'US10Y':      # yield: change in points, not %
            ch = c - pc
        wk = (c / rows[-6][4] - 1) * 100 if len(rows) > 6 and rows[-6][4] else None
        out.append({'k': key, 'n': [en, gu], 'g': grp, 'last': c, 'chg': round(ch, 2) if ch is not None else None,
                    'wk': round(wk, 2) if wk is not None else None, 'd': rows[-1][0],
                    't': dt.datetime.fromtimestamp(y['time'], IST).strftime('%Y-%m-%d %H:%M') if y.get('time') else rows[-1][0]})
        candles[key] = rows
    return out, candles


# ---------------------------------------------------------------- news

def parse_date(s):
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(IST)
    except (TypeError, ValueError):
        return None


def clean(s):
    s = html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))
    return ' '.join(s.split())


def read_feed(src, url):
    r = get(url)
    if not r:
        print('feed failed:', src, url[:80])
        return []
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        print('feed not XML:', src)
        return []
    items = []
    for it in root.iter('item'):
        title = clean(it.findtext('title'))
        link = (it.findtext('link') or '').strip()
        when = parse_date(it.findtext('pubDate') or '')
        source = src
        s_el = it.find('source')
        if s_el is not None and s_el.text:
            source = s_el.text.strip()
            title = re.sub(r'\s+-\s+%s$' % re.escape(source), '', title)
        if title and link:
            items.append({'t': title, 'link': link, 'src': source, 'when': when})
    return items


MARKET_WORDS = re.compile(r'\b(sensex|nifty|stocks?|shares?|markets?|investors?|dalal street|wall street|equit\w*|indices|index)\b', re.I)


# numbers of a company before its result. They can come in the news first, days before any filing: on 31-12-2026
# KALYANKJIL and VMM had such a headline at about 10:00 and nothing at NSE or BSE. The turnover of BSE Ltd (ADTO) is never filed
SALES = re.compile(r'same[- ]store sales|\badto\b|average daily turnover|\b(derivatives?|options?|premium) (premium )?turnover|\bsssg\b|\b(business|quarterly|operational|sales|q[1-4]( fy ?\d+)?) updates?\b|(below|above|beats?|miss(es)?|cuts?|lowers?|raises?) .{0,20}guidance', re.I)


def news_level(tags, syms, title):
    """3 = can move the market now, 2 = important, 1 = for information"""
    market = bool(MARKET_WORDS.search(title)) or bool(syms)
    if 'COMPANY_RISK' in tags and syms:
        return 3
    if 'CRASH' in tags and market:
        return 3
    if 'WAR' in tags and ('CRASH' in tags or 'OIL_FX' in tags or market):
        return 3
    if any(t in tags for t in ('WAR', 'TRADE', 'RATES', 'FNO_RULES', 'OIL_FX', 'ELECTION')) or ('CRASH' in tags) or ('COMPANY_RISK' in tags and market):
        return 2
    return 2 if syms and SALES.search(title) else 1


def norm_key(t):
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', t.lower()).split()[:9])


def news(alias_map, now):
    seen, out = set(), []
    for src, url in FEEDS:
        for it in read_feed(src, url):
            k = norm_key(it['t'])
            if k in seen:
                continue
            seen.add(k)
            if it['when'] and (now - it['when']).total_seconds() > 48 * 3600:
                continue
            tags, score = classify(it['t'])
            syms = match_symbols(it['t'], alias_map)
            if SHOW and SHOW in it['t'].upper():
                print('SHOW rss', it['when'], it['src'], 'kept' if (tags or syms) else 'DROPPED (no tag, no script matched)', tags, syms, it['t'][:140])
            if not tags and not syms:
                continue
            lvl = news_level(tags, syms, it['t'])
            out.append({'t': it['t'], 'link': it['link'], 'src': it['src'],
                        'ts': it['when'].strftime('%Y-%m-%d %H:%M') if it['when'] else '',
                        'tags': tags, 'lvl': lvl, 'syms': syms[:6]})
        time.sleep(0.5)
    out.sort(key=lambda x: x['ts'], reverse=True)
    return out[:400]


# ---------------------------------------------------------------- NSE lists

_nse_ready = False


def nse(url):
    """NSE files often need the cookies of the home page first"""
    global _nse_ready
    r = get(url)
    if r or _nse_ready:
        return r
    _nse_ready = True
    try:
        S.get('https://www.nseindia.com/', timeout=20)
        S.get('https://www.nseindia.com/market-data/securities-available-for-trading', timeout=20)
    except requests.RequestException:
        pass
    r = get(url)
    print('NSE', url.rsplit('/', 1)[-1], 'ok' if r else 'failed')
    return r


def note_new_fo(syms, now):
    """docs/new_fo.csv (symbol,since): scripts that just joined F&O, highlighted on the website for a few
    days (NEWFO_DAYS in docs/common.js). NSE's list changes the evening before, so after 15:30 the first
    day is the next weekday. A script that comes back to F&O gets the new date."""
    if not syms or len(syms) > 40:   # 40+ at once is a broken list, not new scripts
        return
    d = now.date()
    if now.hour * 60 + now.minute >= 15 * 60 + 30:
        d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    path = os.path.join(ROOT, 'docs', 'new_fo.csv')
    rows = {}
    if os.path.exists(path):
        with open(path) as f:
            rows = {r['symbol']: r['since'] for r in csv.DictReader(f)}
    rows.update({s: d.isoformat() for s in syms})
    with open(path, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['symbol', 'since'])
        w.writerows(sorted(rows.items(), key=lambda x: (x[1], x[0])))
    print('new in F&O from %s: %s' % (d, ', '.join(syms)))


def fo_names():
    """F&O symbol -> company name. Refreshed from NSE, cached in data/fo_names.csv"""
    path = os.path.join(ROOT, 'data', 'fo_names.csv')
    cached = {}
    if os.path.exists(path):
        with open(path) as f:
            cached = {r['symbol']: r['name'] for r in csv.DictReader(f)}
    syms = set()
    r = nse('https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv')
    if r:
        for line in r.text.splitlines()[1:]:
            p = [x.strip() for x in line.split(',')]
            if len(p) > 1 and re.fullmatch(r'[A-Z0-9&-]+', p[1] or ''):
                syms.add(p[1])
    if syms and len(set(cached) - syms) > 40:   # 40+ gone at once is a broken list: they would all become historical data
        print('F&O list from NSE not used: %d scripts, %d missing' % (len(syms), len(set(cached) - syms)))
        syms = set()
    names = {}
    r = nse('https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv')
    if r:
        for row in csv.DictReader(io.StringIO(r.text)):
            names[row.get('SYMBOL', '').strip()] = (row.get('NAME OF COMPANY') or '').strip()
    if syms and names:
        new = {s: names.get(s, '') for s in sorted(syms)}
        if new != cached and not DRY_RUN:
            note_new_fo(sorted(set(new) - set(cached)) if cached else [], dt.datetime.now(IST))
            with open(path, 'w', newline='') as f:
                w = csv.writer(f)
                w.writerow(['symbol', 'name'])
                for s, n in new.items():
                    w.writerow([s, n])
        print('F&O names from NSE:', len(new))
        return new
    print('F&O names: using cache', len(cached))
    if not cached:   # last fallback: the script list from the Excel + the alias file
        for name in ('sectors.csv', 'news_aliases.csv'):
            with open(os.path.join(ROOT, 'data', name)) as f:
                cached.update({r['symbol']: '' for r in csv.DictReader(f) if r['symbol'] not in cached})
    return cached


def ban_file(url):
    """one NSE ban list file -> {date (trade date it is for), syms}"""
    r = nse(url)
    if not r:
        return None
    lines = [x.strip() for x in r.text.splitlines() if x.strip()]
    day = ''
    m = re.search(r'(\d{1,2}-[A-Za-z]{3}-\d{4})', lines[0]) if lines else None
    if m:
        try:
            day = dt.datetime.strptime(m.group(1).title(), '%d-%b-%Y').date().isoformat()
        except ValueError:
            pass
    syms = []
    for x in lines[1:]:
        p = [y.strip() for y in x.split(',')]
        if len(p) >= 2 and re.fullmatch(r'[A-Z0-9&-]+', p[1]):
            syms.append(p[1])
    return {'date': day, 'syms': syms}


_ban_prev = {}     # trade date -> the list of the trading day before it (the live run asks every 3 minutes)


def ban_before(date):
    """the ban list of the trading day before `date` (ISO), from NSE's dated files; None if not found"""
    if date not in _ban_prev:
        d = dt.date.fromisoformat(date)
        for i in range(1, 8):
            x = d - dt.timedelta(days=i)
            if x.weekday() > 4:
                continue
            b = ban_file('https://nsearchives.nseindia.com/archives/fo/sec_ban/fo_secban_%s.csv' % x.strftime('%d%m%Y'))
            if b and b['date'] == x.isoformat():
                _ban_prev[date] = b
                break
    return _ban_prev.get(date)


def ban_list():
    """NSE's current ban list. `out` = stocks that were in the list of the trading day before (`prev`) and are not
    in this one: the website shows them in a pop-up at 9:00 and 9:08. Left out when the older list is not known."""
    b = ban_file('https://nsearchives.nseindia.com/content/fo/fo_secban.csv')
    if b and b['date']:
        p = ban_before(b['date'])
        if p:
            b['prev'] = p['date']
            b['out'] = [s for s in p['syms'] if s not in b['syms']]
        print('ban list', b['date'], b['syms'], 'before', p, 'out', b.get('out'))
    return b


BAN_IN, BAN_OUT = 95.0, 80.0   # NSE: ban above 95% of MWPL, released below 80%


def mwpl_file(day):
    """NSE combined OI vs market-wide position limit for one day -> {symbol: (usage %, MWPL in shares)}"""
    r = nse('https://nsearchives.nseindia.com/archives/nsccl/mwpl/combineoi_%s.zip' % day.strftime('%d%m%Y'))
    if not r or not r.content.startswith(b'PK'):
        return None
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
        name = next(n for n in z.namelist() if n.lower().endswith('.csv'))
        rows = list(csv.reader(io.StringIO(z.read(name).decode('latin1'))))
    except (zipfile.BadZipFile, StopIteration, UnicodeDecodeError):
        return None
    head = [h.strip().lower() for h in rows[0]]
    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None
    c_sym, c_mw, c_oi, c_feq = col('nse symbol'), col('mwpl'), col('open interest'), col('future equivalent open interest')
    out = {}
    for r_ in rows[1:]:
        try:
            mw = float(r_[c_mw])
            oi = float(r_[c_feq] if c_feq is not None and r_[c_feq].strip() else r_[c_oi])   # SEBI uses future-equivalent OI
        except (ValueError, IndexError, TypeError):
            continue
        if mw > 0:
            out[r_[c_sym].strip()] = (round(oi / mw * 100, 1), mw)
    return out or None


MWPL_RETRY = 30 * 60      # a day file that is not there yet is asked again after 30 minutes
_mwpl_days = {}           # day -> (time asked, file or None): the live run needs the same files every 3 minutes


def mwpl_day(day):
    at, x = _mwpl_days.get(day, (0, None))
    if x is None and time.time() - at >= MWPL_RETRY:
        x = mwpl_file(day)
        _mwpl_days[day] = (time.time(), x)
    return x


def mwpl(now, ban_syms, fut_oi=None):
    """latest two MWPL files -> watch lists for entering / leaving the F&O ban.
    fut_oi: function(symbols) -> {symbol: futures OI right now}; without it only NSE's end-of-day % is given"""
    today = now.date()
    got = []
    d = today
    for _ in range(10):
        if d.weekday() < 5:
            x = mwpl_day(d)
            if x:
                got.append((d, x))
                if len(got) == 2:
                    break
        d -= dt.timedelta(days=1)
    if not got:
        return None
    day, cur = got[0]
    prev = got[1][1] if len(got) > 1 else {}
    live = live_pct(day, today, cur, ban_syms, fut_oi) if fut_oi else {}
    live_t = now.strftime('%Y-%m-%d %H:%M') if live else None
    rows = []
    for s_, (u, _) in cur.items():
        inban = s_ in ban_syms
        lu = live.get(s_)
        if max(u, lu or 0) < 75 and not inban:
            continue
        p = prev[s_][0] if s_ in prev else None
        rows.append({'s': s_, 'u': u, 'p': p, 'chg': round(u - p, 1) if p is not None else None, 'ban': inban, 'lu': lu})
    rows.sort(key=lambda r: -(r['lu'] if r['lu'] is not None else r['u']))
    print('MWPL', day, 'rows', len(cur), 'watch', len(rows), 'live', len(live), live_t)
    return {'date': day.isoformat(), 'prev': got[1][0].isoformat() if len(got) > 1 else None,
            'in': BAN_IN, 'out': BAN_OUT, 'rows': rows, 'live_t': live_t}


def ban_now(now, fut_oi):
    """ban list + live ban % for the Market Eye run (live_feed.py -> ban_live.json).
    None when NSE did not give the list or the live OI: the last good file then stays on the website."""
    b = ban_list()
    if not b or not b['date']:
        return None
    m = mwpl(now, set(b['syms']), fut_oi)
    if not m or not m['live_t']:
        return None
    return {'updated': now.strftime('%Y-%m-%d %H:%M'), 'ban': b, 'mwpl': m}


# Live ban % = NSE's end-of-day % + FUT_WEIGHT x change in the stock's FUTURES OI since then / MWPL.
# NSE counts future-equivalent OI, netted for each client, so new option contracts hardly move the ban %. (Scaling the %
# by total OI, options included, showed PATANJALI at 104 % on 30-Dec-2026, the day after expiry; NSE's file had 80.1 %.)
# Checked on 764 stock-days above 60 % (26 Oct to 30 Dec 2026): average error 0.65 points, 95 % of days within 2.1;
# with total OI it was 2.4 and 13.5. The weight was fitted on Oct-Nov only and gave the same error in December.
FUT_WEIGHT = 0.82
LIVE_FROM = 55.0          # stocks below this end-of-day % cannot come near the ban in a day: not asked
_fut_prev = {}            # day -> {symbol: futures OI at the close}


def fut_close(day):
    """{symbol: futures OI (shares, all expiries still alive) at the close of `day`} from NSE's F&O bhavcopy"""
    if day not in _fut_prev:
        r = nse('https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_%s_F_0000.csv.zip' % day.strftime('%Y%m%d'))
        if not r or not r.content.startswith(b'PK'):
            return {}
        out = {}
        z = zipfile.ZipFile(io.BytesIO(r.content))
        for x in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), 'latin1')):
            if x['FinInstrmTp'] == 'STF' and x['XpryDt'] > day.isoformat():
                out[x['TckrSymb']] = out.get(x['TckrSymb'], 0) + float(x['OpnIntrst'] or 0)
        _fut_prev[day] = out
    return _fut_prev[day]


def live_pct(day, today, cur, ban_syms, fut_oi):
    """{symbol: estimated ban % right now} of the stocks near the limit; empty once NSE's file of today is out"""
    if day >= today:
        return {}
    base = fut_close(day)
    want = [s for s, (u, _) in cur.items() if base.get(s) and (u >= LIVE_FROM or s in ban_syms)]
    out = {}
    for s, oi in (fut_oi(want) if want else {}).items():
        u, mw = cur[s]
        if 0.5 < oi / base[s] < 1.9:      # outside: a split / bonus today or a bad quote, the old close is not comparable
            out[s] = round(max(0.0, u + FUT_WEIGHT * (oi - base[s]) / mw * 100), 1)
    return out


# ---------------------------------------------------------------- events

def expiry_events(today):
    """NSE monthly expiry = last Tuesday, SENSEX weekly = Thursday, NIFTY weekly = Tuesday (holidays not adjusted)"""
    out = []
    for i in range(0, 15):
        d = today + dt.timedelta(days=i)
        if d.weekday() == 1:
            last = (d + dt.timedelta(days=7)).month != d.month
            out.append({'date': d.isoformat(), 'ev': ['NSE monthly expiry (all stocks + indices)', 'NSE મંથલી એક્સપાયરી (બધા સ્ટોક + ઇન્ડેક્સ)'] if last
                        else ['NIFTY weekly expiry', 'NIFTY વીકલી એક્સપાયરી'], 'imp': 3 if last else 2,
                        'note': ['Expiry-day gamma: premiums swing fast, stop-losses get hit', 'એક્સપાયરી ડે ગામા: પ્રીમિયમ ઝડપથી હાલે, સ્ટોપલોસ ઉડે']})
        if d.weekday() == 3:
            out.append({'date': d.isoformat(), 'ev': ['SENSEX weekly expiry (BSE)', 'SENSEX વીકલી એક્સપાયરી (BSE)'], 'imp': 2,
                        'note': ['Expiry-day gamma on BSE options', 'BSE ઓપ્શનમાં એક્સપાયરી ડે ગામા']})
    return out


def events(today):
    out = expiry_events(today)
    path = os.path.join(ROOT, 'data', 'events.csv')
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                d = dt.date.fromisoformat(r['date'])
            except ValueError:
                continue
            if 0 <= (d - today).days <= 21:
                out.append({'date': d.isoformat(), 'ev': [r['event'], r['event']], 'imp': int(r.get('impact') or 2),
                            'note': [r.get('note', ''), r.get('note', '')]})
    out.sort(key=lambda e: (e['date'], -e['imp']))
    return out


# ---------------------------------------------------------------- risk meter

def risk(mk, items, evs, today, now):
    m = {x['k']: x for x in mk}
    parts = []

    def ch(k):
        return (m.get(k) or {}).get('chg')

    v = m.get('INDIAVIX')
    if v:
        if v['last'] >= 22:
            parts.append((25, ['India VIX is high at %.1f' % v['last'], 'ઇન્ડિયા VIX ઊંચો છે: %.1f' % v['last']]))
        elif v['last'] >= 17:
            parts.append((10, ['India VIX is above normal at %.1f' % v['last'], 'ઇન્ડિયા VIX સામાન્ય કરતાં વધારે: %.1f' % v['last']]))
        if (v['chg'] or 0) >= 8:
            parts.append((20, ['India VIX jumped %+.1f%% today' % v['chg'], 'ઇન્ડિયા VIX આજે %+.1f%% વધ્યો' % v['chg']]))
    u = m.get('VIX')
    if u:
        if u['last'] >= 28:
            parts.append((20, ['US fear index (VIX) is very high at %.1f' % u['last'], 'US ડર ઇન્ડેક્સ (VIX) ખૂબ ઊંચો: %.1f' % u['last']]))
        elif u['last'] >= 20:
            parts.append((8, ['US VIX is elevated at %.1f' % u['last'], 'US VIX વધેલો છે: %.1f' % u['last']]))
        if (u['chg'] or 0) >= 15:
            parts.append((15, ['US VIX jumped %+.1f%%' % u['chg'], 'US VIX %+.1f%% વધ્યો' % u['chg']]))
    for k, nm in (('ESF', ['S&P futures', 'S&P ફ્યુચર']), ('SPX', ['S&P 500', 'S&P 500'])):
        c = ch(k)
        if c is not None and c <= -1:
            parts.append((20 if c <= -2 else 10, ['%s %+.1f%%' % (nm[0], c), '%s %+.1f%%' % (nm[1], c)]))
            break
    asia = [ch(k) for k in ('NIKKEI', 'HSI', 'KOSPI') if ch(k) is not None]
    if asia and min(asia) <= -1.5:
        parts.append((10, ['Asian markets falling (worst %+.1f%%)' % min(asia), 'એશિયન માર્કેટ ઘટ્યા (સૌથી વધુ %+.1f%%)' % min(asia)]))
    c = ch('BRENT')
    if c is not None and abs(c) >= 3:
        parts.append((15 if c > 0 else 5, ['Crude oil %+.1f%%' % c, 'ક્રૂડ ઓઇલ %+.1f%%' % c]))
    c = ch('USDINR')
    if c is not None and c >= 0.4:
        parts.append((10, ['Rupee weak: USD/INR %+.2f%%' % c, 'રૂપિયો નબળો: USD/INR %+.2f%%' % c]))
    for k in ('NIFTY', 'BANKNIFTY'):
        c = ch(k)
        if c is not None and c <= -1.5:
            parts.append((15, ['%s %+.1f%% today' % (k, c), '%s આજે %+.1f%%' % (k, c)]))
            break
    recent = [n for n in items if n['ts'] and (now - dt.datetime.strptime(n['ts'], '%Y-%m-%d %H:%M').replace(tzinfo=IST)).total_seconds() <= 12 * 3600]
    war = sum(1 for n in recent if 'WAR' in n['tags'] and n['lvl'] >= 3)
    crash = sum(1 for n in recent if 'CRASH' in n['tags'] and n['lvl'] >= 3)
    if war >= 2:
        parts.append((min(15, 3 * war), ['%d war/conflict headlines linked to markets in 12 hours' % war, '12 કલાકમાં માર્કેટ સાથે જોડાયેલા %d યુદ્ધ/તણાવના સમાચાર' % war]))
    if crash >= 2:
        parts.append((min(20, 4 * crash), ['%d crash/panic headlines in 12 hours' % crash, '12 કલાકમાં %d ક્રેશ/પેનિકના સમાચાર' % crash]))
    soon = [e for e in evs if e['imp'] >= 3 and e['date'] <= (today + dt.timedelta(days=1)).isoformat() and 'expiry' not in e['ev'][0].lower()]
    if soon:
        parts.append((10, ['Big event today/tomorrow: ' + ', '.join(e['ev'][0] for e in soon), 'આજે/કાલે મોટી ઇવેન્ટ: ' + ', '.join(e['ev'][1] for e in soon)]))
    return risk_meter(parts)


def main():
    now = dt.datetime.now(IST)
    today = now.date()
    mk, candles = markets()
    names = fo_names()
    extra = {}
    with open(os.path.join(ROOT, 'data', 'news_aliases.csv')) as f:
        for r in csv.DictReader(f):
            extra[r['symbol']] = r['aliases'].split('|')
    alias_map = {s: name_aliases(s, n, extra.get(s, ())) for s, n in names.items()}
    for s in INDEXES:
        alias_map[s] = name_aliases(s, '', extra.get(s, ()))
    items = news(alias_map, now)
    bans = ban_list()
    mw = mwpl(now, set((bans or {}).get('syms') or []))
    evs = events(today)
    idx = []
    for k in INDEXES:
        rows = candles.get(k)
        if rows:
            a = candle_traps(rows)
            if a:
                idx.append({'s': k, 'd': rows[-1][0], 'alerts': a})
    out = {'updated': now.strftime('%Y-%m-%d %H:%M'), 'risk': risk(mk, items, evs, today, now), 'markets': mk,
           'events': evs, 'ban': bans, 'mwpl': mw, 'news': items, 'idx': idx,
           'rules': [[c, lab] for c, _, lab, _ in NEWS_RULES]}
    print('markets %d, news %d (high %d), ban %s, events %d, index traps %d, risk %s' % (
        len(mk), len(items), sum(1 for n in items if n['lvl'] == 3), bans and len(bans['syms']), len(evs), len(idx), out['risk']['score']))
    if DRY_RUN:
        for n in [x for x in items if x['lvl'] == 3][:25] + items[:10]:
            print(' ', n['lvl'], n['tags'], n['syms'], n['t'][:100])
        print(json.dumps(out['risk'], ensure_ascii=False)[:600])
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w') as f:
        json.dump(out, f, separators=(',', ':'), ensure_ascii=False)


if __name__ == '__main__':
    main()
