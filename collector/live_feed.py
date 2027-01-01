"""Live corporate news + Market Eye (new day / week / month / 52-week highs and lows, pivot breakouts).

Runs in a loop during market hours (.github/workflows/live.yml), and once per news run after hours
(--news-only, from .github/workflows/news.yml) so evening results and filings also show up.

  Market Eye: every EYE_GAP seconds (default 20) the price of every F&O stock (Angel One FULL quotes,
  5 calls; NSE's "Securities in F&O" list when Angel does not answer). Each time a stock makes a new day high /
  low, or crosses its last-week / last-month / 52-week high or low, or its R1-R3 / S1-S3 pivot,
  an event is saved with the time. Open = High / Open = Low is noted once a day after 09:20.
  -> docs/data/live_eye.json

  Live news: every NEWS_GAP seconds (default 60) the corporate announcements of all listed companies from
  NSE and BSE (results, orders, board meetings, dividends, deals, management changes ...), and every few
  minutes NSE bulk / block deals. The last 3 days are kept.
  -> docs/data/live_news.json

  F&O ban: every BAN_GAP seconds (default 180) the ban list and the live ban % of the stocks near the limit
  (the 15-minute news run also makes them, but GitHub often starts that run only once an hour).
  -> docs/data/ban_live.json

All files go to the private Supabase storage after every update (or stay in docs/data without Supabase).
When the always-on live server (live_stream.py) is running, it writes the Market Eye files (prices every second)
and this run only does the news; if that server goes quiet for over a minute, this run takes the prices again.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY and the Angel One secrets.
  END=HH:MM     stop at this IST time (the workflow picks the window); LIVE_TEST=N: run N rounds and stop.
  DRY_RUN=1     print only, save and upload nothing.
"""
import datetime as dt
import json
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bse  # noqa: E402
import store  # noqa: E402
from orb import Orb  # noqa: E402
from vol_spike import VolSpike  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
# The website downloads the full files once, then only the small update files (_d) every 20-60 s and the
# price list every 3 minutes, so 30 members watching all day stay inside Supabase's free download limit.
EYE = os.path.join(DATA, 'live_eye.json')          # today's events (written every 2 min)
EYE_D = os.path.join(DATA, 'live_eye_d.json')      # events of the last 90 seconds (every check)
EYE_Q = os.path.join(DATA, 'live_q.json')          # price + % change of every F&O stock (every 2 min)
VOL = os.path.join(DATA, 'live_vol.json')          # Volume Spiker: volume pace of every F&O stock (every 2 min)
EYE_ST = os.path.join(DATA, 'live_eye_st.json')    # day high / low seen so far, for a restarted run (not read by the site)
NEWS = os.path.join(DATA, 'live_news.json')        # news of the last days (written every 5 min)
NEWS_D = os.path.join(DATA, 'live_news_d.json')    # news first seen in the last 5 minutes (every minute)
NEWS_CRIT = os.path.join(DATA, 'live_crit.json')   # today's critical F&O news (split, bonus, buyback ...): a pop-up that stays
BAN = os.path.join(DATA, 'ban_live.json')          # F&O ban list + live ban % (every 3 min)
FULL_GAP = 120                 # full event file + price list
NEWS_FULL_GAP = 300
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DRY_RUN = bool(os.environ.get('DRY_RUN'))
EYE_GAP = float(os.environ.get('EYE_GAP', '20'))
NEWS_GAP = float(os.environ.get('NEWS_GAP', '60'))
DEALS_GAP = 300
SHOW_CA = bool(os.environ.get('LIVE_TEST') or os.environ.get('SHOW'))
CA_GAP = 1800        # NSE corporate actions with ex-date today (split, bonus, buyback ...): every 30 minutes
RSS_GAP = float(os.environ.get('RSS_GAP', '120'))   # newspaper / web headlines (ET, Moneycontrol, Mint, BS, Google News)
SPIKE_PCT = 2.0          # a move this big within SPIKE_MIN minutes makes the run search the news for that stock at once
SPIKE_MIN = 5
SPIKE_AGAIN = 30 * 60    # the same stock is searched again after 30 minutes at most
BAN_GAP = float(os.environ.get('BAN_GAP', '180'))
NEWS_DAYS = 3
MAX_EVENTS = 2500
SAME_EVENT_GAP = 15           # a new day high / low of a stock is logged at every check where it goes further
OPEN_CHECK = 9 * 60 + 20      # Open = High / Low is judged after 09:20
NSE_H = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
         'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9',
         'Referer': 'https://www.nseindia.com/market-data/live-equity-market'}

# event codes (the website has the names in English and Gujarati). OL = Open = Low (bullish), OH = Open = High (bearish)
BULL = ('DH', 'WH', 'MH', 'YH', 'OL', 'R1', 'R2', 'R3')
BEAR = ('DL', 'WL', 'ML', 'YL', 'OH', 'S1', 'S2', 'S3')


def now_ist():
    return dt.datetime.now(IST)


def log(*a):
    print(now_ist().strftime('%H:%M:%S'), *a, flush=True)


# ---------------------------------------------------------------- NSE session

class Nse:
    def __init__(self):
        self.s = None
        self.ok_at = 0
        self.last = None

    def fresh(self):
        self.s = requests.Session()
        self.s.headers.update(NSE_H)
        try:
            self.s.get('https://www.nseindia.com/', timeout=20)
            self.s.get('https://www.nseindia.com/market-data/live-equity-market', timeout=20)
        except requests.RequestException:
            pass
        self.ok_at = time.time()

    def json(self, url, tries=2):
        if self.s is None or time.time() - self.ok_at > 20 * 60:     # cookies last a while; renew every 20 min
            self.fresh()
        for i in range(tries):
            try:
                r = self.s.get(url, timeout=25)
                self.last = r.status_code
                if r.status_code == 200 and r.text.strip()[:1] in '[{':
                    return r.json()
            except (requests.RequestException, ValueError):
                pass
            time.sleep(1 + i)
            self.fresh()
        return None


def num(v):
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- prices

def nse_quotes(nse):
    """{symbol: (ltp, open, high, low, prev close)} of every F&O stock"""
    j = nse.json('https://www.nseindia.com/api/equity-stockIndices?index=SECURITIES%20IN%20F%26O')
    out = {}
    rows = (j or {}).get('data') or [] if isinstance(j, dict) else []
    for x in rows:
        s = (x.get('symbol') or '').strip().upper()
        q = [num(x.get(k)) for k in ('lastPrice', 'open', 'dayHigh', 'dayLow', 'previousClose')]
        if s and None not in q and q[0] > 0 and not x.get('priority'):
            out[s] = tuple(q)
    if not out:
        log('nse quotes empty:', type(j).__name__, nse.last, str(rows[:1])[:300] if rows else str(j)[:200])
    return out


IX_NAMES = ('NIFTY', 'BANKNIFTY', 'SENSEX', 'BANKEX')


def index_quotes(api):
    """index level and % change of NIFTY / BANKNIFTY (NSE) and SENSEX / BANKEX (BSE) -> {name: [ltp, pct]}.
    Uses the spot index, not the futures. Never raises: an empty dict when Angel does not answer."""
    try:
        from fetch_iv import INDEX_TOKENS, load_master
        bse = (getattr(load_master, 'bfo', None) or {}).get('spot') or {}
        toks = {('NSE', INDEX_TOKENS[n]): n for n in ('NIFTY', 'BANKNIFTY')}
        toks.update({('BSE', bse[n]): n for n in ('SENSEX', 'BANKEX') if bse.get(n)})
        req = {}
        for ex, t in toks:
            req.setdefault(ex, []).append(t)
        fq = api.full(req)
        out = {}
        for (ex, t), n in toks.items():
            r = fq.get(t) or {}
            ltp, close = num(r.get('ltp')), num(r.get('close'))
            if ltp and ltp > 0:
                out[n] = [round(ltp, 2), round((ltp / close - 1) * 100, 2) if close else None]
        return out
    except Exception as ex:  # noqa: BLE001
        log('index quotes failed:', repr(ex)[:200])
        return {}


class AngelQuotes:
    """Angel One FULL quotes of every F&O stock (one login per run)"""
    def __init__(self):
        self.api = None
        self.tok = None
        self.tried = 0
        self.vol = {}       # symbol -> running volume today (Volume Spiker)
        self.fut = {}       # (symbol, expiry) -> futures token (live ban %)
        self.lock = threading.Lock()    # the ban % is asked from its own thread

    def ready(self):
        """log in once; False when Angel One cannot be used now"""
        if not os.environ.get('ANGEL_API_KEY'):
            return False
        if self.api is None:
            if time.time() - self.tried < 600:      # a failed login is tried again after 10 min only
                return False
            self.tried = time.time()
            from fetch_iv import Angel, load_master
            m = load_master()
            spot, self.fut = m[2], m[5]
            api = Angel()
            api.login()
            self.api = api
            self.tok = {t: n for n, t in spot.items() if t and not t.startswith('999')}
        return True

    def quotes(self):
        try:
            with self.lock:
                if not self.ready():
                    return {}
                fq = self.api.full({'NSE': sorted(self.tok)})
            out = {}
            for t, r in fq.items():
                q = [num(r.get(k)) for k in ('ltp', 'open', 'high', 'low', 'close')]
                if None not in q and q[0] > 0:
                    out[self.tok[t]] = tuple(q)
                    v = num(r.get('tradeVolume'))
                    if v:
                        self.vol[self.tok[t]] = v
            return out
        except Exception as ex:  # noqa: BLE001
            log('angel quotes failed:', repr(ex)[:200])
            self.api = None
            return {}

    def fut_oi(self, syms):
        """{symbol: OI of all its stock futures right now, in shares}; a symbol with a missing quote is left out.
        From 15:00 on expiry day the expiring contract is not counted, as in NSE's end-of-day file."""
        now, syms = now_ist(), set(syms)
        with self.lock:
            if not self.ready():
                return {}
            tok = {t: s for (s, e), t in self.fut.items() if s in syms and (e > now.date() or now.hour < 15)}
            fq = self.api.full({'NFO': sorted(tok)})
        out, bad = {}, set()
        for t, s in tok.items():
            oi = num((fq.get(t) or {}).get('opnInterest'))
            if oi is None:
                bad.add(s)
            else:
                out[s] = out.get(s, 0) + oi
        return {s: v for s, v in out.items() if v > 0 and s not in bad}


def load_px(symbols, today):
    """daily candles of the last ~260 trading days -> {symbol: [[date,o,h,l,c,v], ...]}.
    The workflow restores the daily run's GitHub cache first; a file is downloaded from Supabase only when it
    is missing there or does not have the last trading day yet (saves Supabase download allowance)."""
    b = store.client()
    os.makedirs(os.path.join(DATA, 'px'), exist_ok=True)
    prev = today - dt.timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= dt.timedelta(days=1)
    stats = {'cache': 0, 'download': 0}

    def one(s):
        rel = 'px/%s.json' % re.sub(r'[^A-Z0-9_-]', '_', s)
        path = os.path.join(DATA, rel)
        try:
            with open(path) as f:
                d = json.load(f)['d']
            if d and (d[-1][0] >= prev.isoformat() or b is None):
                stats['cache'] += 1
                return s, d[-270:]
        except (OSError, ValueError, KeyError):
            pass
        if b is None:
            return s, None
        try:
            raw = store.retry(b.download, rel, tries=2)
            stats['download'] += 1
            return s, json.loads(raw)['d'][-270:]
        except Exception:  # noqa: BLE001
            return s, None
    with ThreadPoolExecutor(8) as ex:
        got = dict(ex.map(one, symbols))
    log('price history: %(cache)d from the GitHub cache, %(download)d downloaded' % stats)
    return {s: d for s, d in got.items() if d}


ADJ_RATIOS = (1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 16, 20, 25, 30, 40, 50, 100)


def adj_factor(pc, ref):
    """split / bonus on its ex-date: the quote's previous close (and the price history) are still the old,
    unadjusted price. A fall of more than 37 % at the open is taken as that, and the nearest usual ratio returned
    (Bosch, Dec 2026: 1 share -> 5 by split and x4 by 3:1 bonus = 20). 1 = nothing to adjust."""
    if not pc or not ref or pc / ref < 1.6:
        return 1
    r = pc / ref
    f = min(ADJ_RATIOS, key=lambda x: abs(math.log(r / x)))
    return f if abs(math.log(r / f)) < math.log(1.25) else 1


def levels(rows, today):
    """yesterday's pivots and the highs / lows of the days before today"""
    rows = [r for r in rows if r[0] < today]
    if not rows:
        return None
    h, l, c = rows[-1][2], rows[-1][3], rows[-1][4]
    p = (h + l + c) / 3
    lv = {'R1': 2 * p - l, 'S1': 2 * p - h, 'R2': p + (h - l), 'S2': p - (h - l),
          'R3': h + 2 * (p - l), 'S3': l - 2 * (h - p)}
    for code, n in (('W', 5), ('M', 21), ('Y', 250)):
        part = rows[-n:]
        lv[code + 'H'] = max(r[2] for r in part)
        lv[code + 'L'] = min(r[3] for r in part)
    return {k: round(v, 2) for k, v in lv.items()}


class Eye:
    def __init__(self, today):
        self.day = today.isoformat()
        self.ev = []            # [time, symbol, ltp, chg %, code]
        self.st = {}            # symbol -> [high, low] at the last check
        self.last = {}          # (symbol, code) -> unix time of the last event
        self.done = set()       # (symbol, code) once-a-day events already logged
        self.lv = {}
        self.adj = {}           # symbol -> split / bonus factor on its ex-date (old prices / factor)
        self.q = {}
        self.ix = {}            # NIFTY / BANKNIFTY / SENSEX / BANKEX -> [ltp, pct] (index box on the IV dashboard)
        self.src = ''
        self.n = 0              # events logged today (index of the next event); the site asks for events after its own count
        old = read_json(EYE)
        if old and old.get('day') == self.day:     # a restarted run continues the same day
            self.ev = old.get('ev') or []
            self.n = old.get('n') or len(self.ev)
            st = read_json(EYE_ST) or {}
            self.st = st.get('st') or {} if st.get('day') == self.day else {}
            for e in self.ev:
                if e[4] not in ('DH', 'DL'):
                    self.done.add((e[1], e[4]))

    def add(self, t, s, q, code, early=0):
        k = (s, code)
        if code in ('DH', 'DL'):
            if time.time() - self.last.get(k, 0) < SAME_EVENT_GAP:
                return
        elif k in self.done:
            return
        self.done.add(k)
        self.last[k] = time.time()
        ltp, pc = q[0], q[4]
        # early = 1: crossed before this run first saw the stock today (the time is when it was seen)
        self.ev.append([t, s, round(ltp, 2), round((ltp / pc - 1) * 100, 2) if pc else None, code] + ([1] if early else []))
        self.n += 1

    def update(self, quotes, now):
        t = now.strftime('%H:%M:%S')
        mins = now.hour * 60 + now.minute
        n0 = len(self.ev)
        for s, q in quotes.items():
            ltp, op, hi, lo, pc = q
            if hi <= 0 or lo <= 0:
                continue
            f = self.adj.get(s)
            if f is None:
                f = self.adj[s] = adj_factor(pc, op if op > 0 else ltp)
                if f != 1:
                    log('eye: %s looks like a split / bonus ex-date, old prices / %s' % (s, f))
                    if s in self.lv:
                        self.lv[s] = {k: round(v / f, 2) for k, v in self.lv[s].items()}
            if f != 1:
                pc = pc / f
                q = (ltp, op, hi, lo, pc)
            prev = self.st.get(s)
            lv = self.lv.get(s) or {}
            if prev:
                h0, l0 = prev
                if hi > h0:
                    self.add(t, s, q, 'DH')
                if lo < l0:
                    self.add(t, s, q, 'DL')
            else:       # first look today: levels crossed since the open count from yesterday's close
                h0, l0 = max(pc, op) if pc else op, min(pc, op) if pc else op
                h0 = min(h0, hi)
                l0 = max(l0, lo)
            for a, b in (('WH', 'WH'), ('MH', 'MH'), ('YH', 'YH'), ('R1', 'R1'), ('R2', 'R2'), ('R3', 'R3')):
                x = lv.get(a)
                if x and h0 <= x < hi:
                    self.add(t, s, q, b, not prev)
            for a, b in (('WL', 'WL'), ('ML', 'ML'), ('YL', 'YL'), ('S1', 'S1'), ('S2', 'S2'), ('S3', 'S3')):
                x = lv.get(a)
                if x and lo < x <= l0:
                    self.add(t, s, q, b, not prev)
            if mins >= OPEN_CHECK and op > 0:
                if abs(op - hi) < 1e-6 and ltp < op:
                    self.add(t, s, q, 'OH')
                if abs(op - lo) < 1e-6 and ltp > op:
                    self.add(t, s, q, 'OL')
            self.st[s] = [hi, lo]
            # price, % change, 1 = at the day high now / -1 = at the day low now
            self.q[s] = [round(ltp, 2), round((ltp / pc - 1) * 100, 2) if pc else None, 1 if ltp >= hi else -1 if ltp <= lo else 0]
        # newest first on the page; keep the newest MAX_EVENTS
        if len(self.ev) > MAX_EVENTS:
            self.ev = self.ev[-MAX_EVENTS:]
        return len(self.ev) - n0

    def head(self, now):
        return {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'day': self.day, 'src': self.src, 'n': self.n}

    def dump(self, now):
        return dict(self.head(now), ev=self.ev)

    def delta(self, now):
        """events of the last 90 seconds; the first one has index n - len(ev)"""
        since = (now - dt.timedelta(seconds=90)).strftime('%H:%M:%S')
        k = len(self.ev)
        while k > 0 and self.ev[k - 1][0] >= since:
            k -= 1
        return dict(self.head(now), ev=self.ev[k:])

    def prices(self, now):
        out = {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'q': self.q}
        if self.ix:
            out['ix'] = self.ix
        return out


# ---------------------------------------------------------------- news

CATS = [   # (code, words) checked in this order on the category + headline
    ('res', r'financial result|quarterly result|audited result|unaudited result|results? for the (quarter|year)|outcome of board meeting.*result'),
    ('ord', r'\border\b|orders\b|contract|letter of award|\bloa\b|bagged|bags |awarded|work order|purchase order|tender'),
    ('deal', r'acqui|merger|amalgamat|demerger|scheme of arrangement|stake|joint venture|\bjv\b|divest|slump sale|takeover|open offer|subsidiary|investment in'),
    ('ca', r'dividend|bonus|split|sub-division|buy.?back|rights issue|record date|book closure|qip|preferential|fund rais|ncd|debenture|allotment'),
    ('mgmt', r'appoint|resign|cessation|re-designat|managing director|\bceo\b|\bcfo\b|director|auditor|key managerial'),
    ('rate', r'credit rating|rating'),
    ('brd', r'board meeting|outcome of board|agm|egm|postal ballot|shareholders meeting'),
    ('reg', r'sebi|penalty|show cause|litigation|order of|tribunal|nclt|court|search|income tax|gst|raid|fraud|default|insolven'),
    ('meet', r'analyst|investor meet|institutional investor|con\.? ?call|earnings call|conference call|presentation|press release|media release'),
]
CATS = [(c, re.compile(w, re.I)) for c, w in CATS]
NOISE = re.compile(r'trading window|newspaper|loss of share|duplicate share|share certificate|reg(ulation)?\.? ?74 ?\(5\)|'
                   r'compliance certificate|certificate under reg|esop|esos|employee stock|kyc|transmission|'
                   r'closure of trading|statement of investor complaints|demat|updates?$|copy of', re.I)
SUBJECT_ONLY = re.compile(r'^(general updates?|updates?|others?|announcement under regulation 30 \(lodr\)[\s\-]*\w*)$', re.I)


def category(*texts):
    t = ' '.join(x or '' for x in texts)
    for c, rx in CATS:
        if rx.search(t):
            return c
    return 'oth'


def tidy(text, name=''):
    t = ' '.join((text or '').split())
    t = re.sub(r'^(M/s\.?\s*)?' + re.escape(name) + r'\s*', '', t, flags=re.I) if name else t
    t = re.sub(r'^(has|have)\s+informed\s+(the\s+)?exchange\s+(about|regarding|that)\s+', '', t, flags=re.I)
    t = re.sub(r'^(limited|ltd\.?)\s+(has|have)\s+informed\s+(the\s+)?exchange\s+(about|regarding|that)\s+', '', t, flags=re.I)
    t = t[:1].upper() + t[1:]
    return t[:260] + ('…' if len(t) > 260 else '')


def nse_time(v):
    for fmt in ('%d-%b-%Y %H:%M:%S', '%Y-%m-%d %H:%M:%S', '%d-%b-%Y %H:%M'):
        try:
            return dt.datetime.strptime((v or '').strip(), fmt)
        except ValueError:
            pass
    return None


def nse_news(nse, day_from, day_to, fo):
    url = 'https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=%s&to_date=%s' % (
        day_from.strftime('%d-%m-%Y'), day_to.strftime('%d-%m-%Y'))
    j = nse.json(url)
    if j is None:
        return None
    out = []
    for x in j if isinstance(j, list) else (j.get('data') or []):
        t = nse_time(x.get('an_dt') or x.get('sort_date'))
        sym = (x.get('symbol') or '').strip().upper()
        if not t or not sym:
            continue
        name = (x.get('sm_name') or '').strip()
        subj = (x.get('desc') or '').strip()
        body = (x.get('attchmntText') or '').strip()
        head = tidy(body, name) if body and len(body) > 12 else subj
        out.append({'id': 'N' + str(x.get('seq_id') or (sym + t.strftime('%Y%m%d%H%M%S'))), 't': t.strftime('%Y-%m-%d %H:%M:%S'),
                    's': sym, 'n': name, 'sub': subj if not SUBJECT_ONLY.match(subj) else '', 'h': head,
                    'c': category(subj, body[:300]), 'z': 1 if NOISE.search(subj + ' ' + body[:160]) else 0,
                    'src': 'NSE', 'u': (x.get('attchmntFile') or '').strip(), 'fo': 1 if sym in fo else 0})
    return out


def bse_news(s, day_from, day_to, c2s, pages=3):
    out = []
    for page in range(1, pages + 1):
        d = bse.get(s, 'AnnSubCategoryGetData/w', pageno=page, strCat=-1, strPrevDate=day_from.strftime('%Y%m%d'),
                    strScrip='', strSearch='P', strToDate=day_to.strftime('%Y%m%d'), strType='C', subcategory=-1)
        rows = (d or {}).get('Table') or []
        for x in rows:
            t = bse.pdate(x.get('NEWS_DT') or x.get('DT_TM') or '')
            if not t:
                continue
            code = str(x.get('SCRIP_CD') or '').strip()
            name = (x.get('SLONGNAME') or '').strip()
            subj = (x.get('NEWSSUB') or '').strip()
            head = (x.get('HEADLINE') or '').strip() or subj
            cat = ' '.join(filter(None, [x.get('CATEGORYNAME'), x.get('SUBCATNAME')]))
            sym = c2s.get(code, '')
            out.append({'id': 'B' + str(x.get('NEWSID') or ''), 't': t.strftime('%Y-%m-%d %H:%M:%S'), 's': sym,
                        'n': name, 'sub': cat, 'h': tidy(head, name), 'c': category(cat, subj, head[:300]),
                        'z': 1 if NOISE.search(cat + ' ' + subj + ' ' + head[:160]) else 0, 'src': 'BSE', 'bse': code,
                        'u': bse.PDF + x['ATTACHMENTNAME'] if x.get('ATTACHMENTNAME') else '', 'fo': 1 if sym else 0})
        if len(rows) < 20:
            break
        time.sleep(0.6)
    return out


def deals(nse, fo):
    """today's NSE bulk and block deals"""
    j = nse.json('https://www.nseindia.com/api/snapshot-capital-market-largedeal')
    if not j:
        return None
    out = []
    for key, kind in (('BLOCK_DEALS_DATA', 'Block'), ('BULK_DEALS_DATA', 'Bulk')):
        for x in j.get(key) or []:
            sym = (x.get('symbol') or '').strip().upper()
            d = bse.pdate(x.get('date') or '')
            qty, px = num(x.get('qty')), num(x.get('watp'))
            if not sym or not d:
                continue
            side = (x.get('buySell') or '').strip().upper()
            val = qty * px / 1e7 if qty and px else None
            h = '%s deal: %s %s %s shares @ ₹%s%s' % (
                kind, (x.get('clientName') or '').strip().title(), 'bought' if side.startswith('B') else 'sold' if side.startswith('S') else side.lower(),
                '{:,.0f}'.format(qty) if qty else '?', ('%.2f' % px) if px else '?', ' (₹%.1f Cr)' % val if val else '')
            out.append({'id': 'D%s%s%s%s%s' % (kind[0], sym, d.strftime('%Y%m%d'), side[:1], int(qty or 0)), 't': '', 'day': d.strftime('%Y-%m-%d'),
                        's': sym, 'n': (x.get('name') or '').strip(), 'sub': kind + ' deal', 'h': h, 'c': 'blk', 'z': 0,
                        'src': 'NSE', 'u': '', 'fo': 1 if sym in fo else 0, 'cr': round(val, 1) if val else None})
    return out


def corp_actions(nse, day, fo):
    """F&O stocks whose split / bonus / buyback / rights / demerger has its ex-date on this day (price and option
    strikes get adjusted that morning): one item per stock"""
    d = day.strftime('%d-%m-%Y')
    j = nse.json('https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=%s&to_date=%s' % (d, d))
    if j is None:
        return None
    by = {}
    for x in j if isinstance(j, list) else (j.get('data') or []):
        sym = (x.get('symbol') or '').strip().upper()
        subj = ' '.join((x.get('subject') or '').split())
        if sym not in fo or not subj or not any(rx.search(subj) for k, rx in CRIT if k in ('split', 'bonus', 'buyback', 'rights', 'demerger')):
            continue
        b = by.setdefault(sym, {'n': (x.get('comp') or '').strip(), 'subj': [], 'rec': (x.get('recDate') or '').strip()})
        if subj not in b['subj']:
            b['subj'].append(subj)
    out = []
    for sym, b in by.items():
        h = 'Ex-date today: %s%s' % (' + '.join(b['subj']), ' (record date %s)' % b['rec'] if b['rec'] and b['rec'] != '-' else '')
        out.append({'id': 'X%s%s' % (sym, day.strftime('%Y%m%d')), 't': day.isoformat() + ' 09:00:00', 's': sym, 'n': b['n'],
                    'sub': 'Corporate action', 'h': h, 'c': 'ca', 'z': 0, 'src': 'NSE', 'u': '', 'fo': 1})
    return out


def same_story(a, b):
    """NSE and BSE copies of one filing: same company, within 45 minutes, similar category"""
    if abs((dt.datetime.fromisoformat(a['t']) - dt.datetime.fromisoformat(b['t'])).total_seconds()) > 45 * 60:
        return False
    return a['c'] == b['c']


# critical news: kind, words. Shown in a pop-up that stays on every page until the member presses OK.
CRIT = [(k, re.compile(w, re.I)) for k, w in [
    ('split', r'\b(stock|share|equity|face value) split|split of (equity )?shares|sub-?division|\bsplit\b.{0,25}\bbonus\b|\bbonus\b.{0,25}\bsplit\b'),
    ('bonus', r'\bbonus (issue|shares?|equity|\d+ ?: ?\d+)|issue of bonus|\bsplit\b.{0,25}\bbonus\b|\bbonus\b.{0,25}\bsplit\b'),
    ('buyback', r'buy.?back'),
    ('demerger', r'de-?merger|spin.?off|hive.?off'),
    ('merger', r'\bmerger\b|amalgamation|scheme of arrangement'),
    ('offer', r'open offer|takeover|delist'),
    ('rights', r'rights issue|issue of (equity )?shares on rights|\brights \d+ ?: ?\d+'),
    ('fraud', r'\bfraud|forensic audit|\bdefault(ed)? (on|in)|insolvency|\bcirp\b|\bnclt\b.{0,40}admit'),
    ('auditor', r'(resignation|cessation) of (the )?(statutory )?auditor|auditor.{0,20}resign'),
]]
NOT_CRIT = re.compile(r'newspaper|trading window|clarification sought|record date.{0,30}(dividend|agm)|postal ballot results?|esop|esos', re.I)


def critical_kind(x):
    if not x.get('fo') or x.get('z') or not x.get('s'):
        return None
    t = (x.get('h') or '') + ' ' + (x.get('sub') or '')
    if NOT_CRIT.search(t):
        return None
    kinds = [k for k, rx in CRIT if rx.search(t)]
    return '+'.join(kinds) if kinds else None


class News:
    def __init__(self):
        old = read_json(NEWS) or {}
        self.items = {x['id']: x for x in old.get('items') or []}
        self.ok = old.get('ok') or {}
        self.s_bse = bse.session()
        m = bse.load_map()
        self.c2s = bse.code_to_symbol(m)
        self.name2sym = {}
        self.fo = set(bse.fo_names())
        self.deals_at = 0
        self.ca_at = 0

    def update(self, nse, now, pages=3):
        today = now.date()
        n0 = len(self.items)
        frm = today - dt.timedelta(days=1)
        got = nse_news(nse, frm if now.hour < 10 else today, today, self.fo)
        if got is not None:
            self.ok['nse'] = now.strftime('%Y-%m-%d %H:%M')
            for x in got:
                self.put(x, now)
                self.name2sym[bse.norm(x['n'])] = x['s']
        try:
            b = bse_news(self.s_bse, today if now.hour >= 10 else frm, today, self.c2s, pages)
            self.ok['bse'] = now.strftime('%Y-%m-%d %H:%M')
        except Exception as ex:  # noqa: BLE001
            log('bse news failed', repr(ex)[:160])
            b = []
        nse_by_sym = {}
        for x in self.items.values():
            if x['src'] == 'NSE' and x['c'] != 'blk':
                nse_by_sym.setdefault(x['s'], []).append(x)
        for x in b:
            if not x['s']:
                x['s'] = self.name2sym.get(bse.norm(x['n']), '')
                x['fo'] = 1 if x['s'] in self.fo else 0
            # a company on both exchanges files the same thing twice: keep the NSE copy
            if x['s'] and any(same_story(x, y) for y in nse_by_sym.get(x['s'], [])):
                self.items.pop(x['id'], None)
                continue
            self.put(x, now)
        if time.time() - self.deals_at > DEALS_GAP:
            self.deals_at = time.time()
            d = deals(nse, self.fo)
            if d is not None:
                self.ok['deals'] = now.strftime('%Y-%m-%d %H:%M')
                for x in d:     # NSE gives only the date: the time is when the deal was first seen here
                    if x['day'] < today.isoformat():
                        x['t'] = x['day'] + ' 16:00:00'
                    else:
                        x['t'] = self.items[x['id']]['t'] if x['id'] in self.items else now.strftime('%Y-%m-%d %H:%M:%S')
                    self.put(x, now)
        if time.time() - self.ca_at > CA_GAP:
            self.ca_at = time.time()
            try:
                ca = corp_actions(nse, today, self.fo)
            except Exception as ex:  # noqa: BLE001
                log('corporate actions failed', repr(ex)[:160])
                ca = None
            if ca is not None:
                self.ok['ca'] = now.strftime('%Y-%m-%d %H:%M')
                for x in ca:
                    self.put(x, now)
                if SHOW_CA:
                    log('corporate actions with ex-date today (F&O):', len(ca), [(x['s'], x['h'][:120]) for x in ca])
        cut = (today - dt.timedelta(days=NEWS_DAYS)).isoformat()
        cut_z = today.isoformat()      # routine filings only for today
        self.items = {k: v for k, v in self.items.items() if v['t'] >= (cut_z if v.get('z') else cut)}
        return len(self.items) - n0

    def put(self, x, now):
        """add or refresh an item; 'a' = when it was first seen here (the update file sends the new ones)"""
        old = self.items.get(x['id'])
        x['a'] = old['a'] if old and old.get('a') else now.strftime('%Y-%m-%d %H:%M:%S')
        self.items[x['id']] = x

    def dump(self, now):
        items = sorted(self.items.values(), key=lambda x: x['t'], reverse=True)[:1300]
        return {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'ok': self.ok, 'items': items}

    def delta(self, now):
        since = (now - dt.timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')
        items = sorted((x for x in self.items.values() if x.get('a', '') >= since), key=lambda x: x['t'], reverse=True)[:300]
        return {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'ok': self.ok, 'items': items}

    def critical(self, now):
        """critical F&O news of the last 24 hours (small file for the pop-up on every page)"""
        since = (now - dt.timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
        out = []
        for x in sorted(self.items.values(), key=lambda x: x['t'], reverse=True):
            if x['t'] >= since:
                k = critical_kind(x)
                if k:
                    out.append(dict(x, k=k))
        return {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'items': out[:40]}


# ---------------------------------------------------------------- files

def read_json(path):
    rel = os.path.relpath(path, DATA).replace(os.sep, '/')
    b = store.client()
    if b is not None:
        try:
            return json.loads(store.retry(b.download, rel, tries=2))
        except Exception:  # noqa: BLE001
            return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(path, obj):
    if DRY_RUN:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, separators=(',', ':'), ensure_ascii=False)
    if store.client() is not None:
        rel = os.path.relpath(path, DATA).replace(os.sep, '/')
        try:
            store.upload_file(rel, tries=3)
        except Exception as ex:  # noqa: BLE001
            log('upload failed', rel, type(ex).__name__)


_live = {'at': 0, 'ok': False}


def server_live():
    """True while the always-on live server (collector/live_stream.py) is writing live_eye_d.json (checked every 20 s)"""
    if time.time() - _live['at'] < 15:
        return _live['ok']
    _live['at'] = time.time()
    d = read_json(EYE_D) if store.client() is not None else None
    ok = False
    if d and d.get('ws') and d.get('t'):
        try:
            age = (now_ist().replace(tzinfo=None) - dt.datetime.fromisoformat(d['t'])).total_seconds()
            ok = age < 75
        except ValueError:
            pass
    _live['ok'] = ok
    return ok


def ban_update(angel):
    """F&O ban list and live ban % -> ban_live.json. Runs in its own thread, so a slow NSE never holds up the prices."""
    try:
        import fetch_news
        d = fetch_news.ban_now(now_ist(), angel.fut_oi)
        if not d:
            log('ban: no list from NSE or no live futures OI this time')
            return
        save(BAN, d)
        log('ban: %d in ban, %d watched, futures OI of %s' % (len(d['ban']['syms']), len(d['mwpl']['rows']), d['mwpl']['live_t']),
            ' '.join('%s %s>%s' % (r['s'], r['u'], r['lu']) for r in d['mwpl']['rows']))
    except Exception as ex:  # noqa: BLE001
        log('ban failed:', repr(ex)[:200])


def market_day(d):
    return d.weekday() < 5


def end_time(now):
    """the workflow passes END; without it: first half ends 12:20, the rest 15:40"""
    e = os.environ.get('END')
    if not e:
        e = '12:20' if now.hour * 60 + now.minute < 12 * 60 else '15:40'
    h, m = map(int, e.split(':'))
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


_ALIAS = None


def alias_map():
    """F&O symbol -> names it goes by in headlines (same as the news run)"""
    global _ALIAS
    if _ALIAS is None:
        import csv
        import fetch_news
        extra = {}
        with open(os.path.join(ROOT, 'data', 'news_aliases.csv')) as f:
            for r in csv.DictReader(f):
                extra[r['symbol']] = r['aliases'].split('|')
        _ALIAS = {s: fetch_news.name_aliases(s, n, extra.get(s, ())) for s, n in bse.fo_names().items()}
        for s in fetch_news.INDEXES:
            _ALIAS[s] = fetch_news.name_aliases(s, '', extra.get(s, ()))
    return _ALIAS


def rss_item(n, fo):
    """one headline of fetch_news.news() -> a Live News item (category 'mkt')"""
    import hashlib
    import fetch_news
    syms = n.get('syms') or []
    return {'id': 'M' + hashlib.md5(fetch_news.norm_key(n['t']).encode()).hexdigest()[:12], 't': n['ts'] + ':00',
            's': syms[0] if syms else '', 'ss': syms, 'n': '', 'sub': '', 'h': n['t'], 'c': 'mkt', 'z': 0,
            'src': n['src'], 'u': n['link'], 'fo': 1 if any(x in fo for x in syms) else 0, 'lvl': n.get('lvl', 1)}


def rss_update(fo):
    """newspaper and web headlines that name an F&O stock or can move the market (runs in its own thread)"""
    import fetch_news
    try:
        got = fetch_news.news(alias_map(), now_ist())
        return [rss_item(n, fo) for n in got if n.get('ts')]
    except Exception as ex:  # noqa: BLE001
        log('headlines failed:', repr(ex)[:200])
        return None


def tell_sales(news, items, now):
    """one Telegram message for each new headline with sales numbers of an F&O stock, at most one per stock and day"""
    import alert
    import fetch_news
    day = now.strftime('%Y-%m-%d')
    told = {s for x in news.items.values() if x['c'] == 'mkt' and x['t'][:10] == day and fetch_news.SALES.search(x['h']) for s in x.get('ss') or []}
    for x in items:
        new = [s for s in x.get('ss') or [] if s in news.fo and s not in told]
        if new and x['id'] not in news.items and x['t'][:10] == day and fetch_news.SALES.search(x['h']):
            told.update(new)
            alert.send('%s: %s\n%s, %s\nNews headline, not checked with a filing.\n%s' % (', '.join(new), x['h'], x['src'], x['t'][11:16], x['u']), '📊 ')


def start_updates(news, now, told):
    """a company filed a business update: start the "Live results watch" run now. It sends the Telegram message and makes the
    Business Update Alert page again; its own schedule can be an hour late. told = (symbol, month) already handled"""
    import business_updates as U
    if not told:
        told.update((s, t.strftime('%Y-%m')) for (s, _), v in U.load().items() for t in v)
        told.add(None)
    day = (now.date() - dt.timedelta(days=1)).isoformat()
    new = {}
    for s, t, k in sorted(U.pick_items([x for x in news.items.values() if x['t'] >= day], news.fo), key=lambda r: r[1]):
        if (s, t.strftime('%Y-%m')) not in told:
            new.setdefault((s, t.strftime('%Y-%m')), '%s,%s,%s' % (s, t.strftime('%Y-%m-%d %H:%M'), k))
    if not new:
        return
    told.update(new)
    log('business update filed:', '; '.join(new.values()))
    tok, repo = os.environ.get('GH_TOKEN'), os.environ.get('GITHUB_REPOSITORY')
    if tok and repo and not DRY_RUN:
        r = requests.post('https://api.github.com/repos/%s/actions/workflows/results-live.yml/dispatches' % repo, json={'ref': 'main', 'inputs': {'updates': ';'.join(new.values())}}, timeout=20,
                          headers={'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json'})
        log('results watch started:', r.status_code)


def spike_search(sym, fo):
    """a stock just jumped or fell: look for its news on Google News and BSE right away"""
    import fetch_news
    from urllib.parse import quote
    names = [a for a in alias_map().get(sym, []) if len(a) > 3][:2] or [sym]
    q = ' OR '.join('"%s"' % a for a in names) + ' when:1d'
    out = []
    try:
        now = now_ist()
        for it in fetch_news.read_feed('Google News', fetch_news.GN % quote(q)):
            if it['when'] and (now - it['when']).total_seconds() > 24 * 3600:
                continue
            syms = fetch_news.match_symbols(it['t'], alias_map())
            if sym not in syms:
                continue
            tags, _ = fetch_news.classify(it['t'])
            out.append(rss_item({'t': it['t'], 'link': it['link'], 'src': it['src'], 'syms': syms, 'lvl': 2,
                                 'ts': it['when'].strftime('%Y-%m-%d %H:%M') if it['when'] else now.strftime('%Y-%m-%d %H:%M')}, fo))
        log('spike %s: %d headlines' % (sym, len(out)))
    except Exception as ex:  # noqa: BLE001
        log('spike search failed', sym, repr(ex)[:160])
    return out


class Spikes:
    """stocks that moved SPIKE_PCT % or more within SPIKE_MIN minutes"""
    def __init__(self):
        self.hist = {}     # symbol -> [(unix time, price)]
        self.done = {}

    def check(self, q):
        t = time.time()
        out = []
        for s, v in q.items():
            h = self.hist.setdefault(s, [])
            h.append((t, v[0]))
            while h and t - h[0][0] > SPIKE_MIN * 60:
                h.pop(0)
            lo, hi = min(p for _, p in h), max(p for _, p in h)
            if lo > 0 and (hi / lo - 1) * 100 >= SPIKE_PCT and t - self.done.get(s, 0) > SPIKE_AGAIN:
                self.done[s] = t
                out.append(s)
        return out


def main():
    now = now_ist()
    nse = Nse()
    if '--news-only' in sys.argv:
        n = News()
        added = n.update(nse, now, pages=6)
        got = rss_update(n.fo) or []
        if not 9 * 60 + 15 <= now.hour * 60 + now.minute <= 15 * 60 + 31 or not market_day(now.date()):      # else the live run tells it
            tell_sales(n, got, now)
            try:
                start_updates(n, now, set())
            except Exception as ex:  # noqa: BLE001
                log('business updates:', repr(ex)[:120])
        for x in got:
            n.put(x, now)
        log('news: +%d, %d kept' % (added, len(n.items)), n.ok)
        save(NEWS, n.dump(now_ist()))
        save(NEWS_D, n.delta(now_ist()))
        save(NEWS_CRIT, n.critical(now_ist()))
        return
    test = int(os.environ.get('LIVE_TEST') or 0)
    end = end_time(now)
    if not test and (now >= end or not market_day(now.date())) and not os.environ.get('FORCE'):
        log('outside the live window, nothing to do')
        return
    eye = Eye(now.date())
    fo = sorted(bse.fo_names())
    px = load_px(fo, now.date())
    eye.lv = {s: v for s, v in ((s, levels(rows, eye.day)) for s, rows in px.items()) if v}
    log('levels for %d of %d F&O stocks' % (len(eye.lv), len(fo)))
    news = News()
    angel = AngelQuotes()
    vspike = VolSpike(px, now.date())
    orb = Orb(now.date(), dry=DRY_RUN)
    next_eye = next_news = 0
    full_at = news_full_at = 0
    rounds = 0
    ban_at, ban_job = 0, None
    ban_pool = ThreadPoolExecutor(1)
    rss_at, rss_job = 0, None
    rss_pool = ThreadPoolExecutor(2)
    spikes, spike_jobs = Spikes(), []
    told = set()
    writer = True       # False while the live server writes the Market Eye files
    while True:
        now = now_ist()
        if test and rounds >= test:
            break
        if not test and now >= end:
            break
        mins = now.hour * 60 + now.minute
        if time.time() >= next_eye:
            next_eye = time.time() + EYE_GAP
            if (9 * 60 + 15 <= mins <= 15 * 60 + 31 or test) and server_live():
                # the always-on live server (live_stream.py) is sending the prices: it writes the same files
                if writer:
                    log('eye: the live server has the prices, this run only watches the news')
                writer = False
            elif 9 * 60 + 15 <= mins <= 15 * 60 + 31 or test:
                if not writer and rounds:
                    # the live server stopped: carry on from the events it saved
                    log('eye: the live server is quiet, this run takes the prices again')
                    lv, adj = eye.lv, eye.adj
                    eye = Eye(now.date())
                    eye.lv, eye.adj = lv, adj
                    orb = Orb(now.date(), dry=DRY_RUN)
                writer = True
                # Angel One first (NSE's price list answers 404 to GitHub's servers); NSE when Angel fails
                q, src = angel.quotes(), 'Angel'
                if len(q) < 50:
                    q, src = nse_quotes(nse), 'NSE'
                if q:
                    eye.src = src
                    added = eye.update(q, now)
                    orb.note(q, now)
                    if src == 'Angel':
                        try:        # Volume Spiker never holds up the Market Eye
                            vspike.add(angel.vol, {k: v[0] for k, v in q.items()})
                        except Exception as ex:  # noqa: BLE001
                            log('volume spiker:', repr(ex)[:120])
                    for sym in spikes.check(q):
                        spike_jobs.append(rss_pool.submit(spike_search, sym, news.fo))
                    save(EYE_D, eye.delta(now))
                    if time.time() - full_at >= FULL_GAP:
                        full_at = time.time()
                        save(EYE, eye.dump(now))
                        if angel.api is not None:
                            eye.ix = index_quotes(angel.api) or eye.ix
                        save(EYE_Q, eye.prices(now))
                        save(EYE_ST, {'day': eye.day, 'st': eye.st})
                        try:        # opening range of the Trade Planner: never holds up the Market Eye
                            orb.fill(angel.api, {t: n for t, n in (angel.tok or {}).items() if n in q}, now)
                            orb.save(now)
                        except Exception as ex:  # noqa: BLE001
                            log('opening range:', repr(ex)[:120])
                        try:
                            if vspike.h:
                                save(VOL, vspike.dump(now, eye.adj))
                        except Exception as ex:  # noqa: BLE001
                            log('volume spiker:', repr(ex)[:120])
                    log('eye %s: %d stocks, +%d events (%d today)' % (src, len(q), added, len(eye.ev)))
                    if test:
                        for e in eye.ev[-8:]:
                            print('   ', e)
                        log('sizes (bytes): full %d, update %d, prices %d' % tuple(
                            len(json.dumps(x, separators=(',', ':'), ensure_ascii=False).encode()) for x in (eye.dump(now), eye.delta(now), eye.prices(now))))
                else:
                    log('eye: no prices this round')
            rounds += 1
        if (9 * 60 + 15 <= mins or test) and time.time() - ban_at >= BAN_GAP and (ban_job is None or ban_job.done()):
            ban_at = time.time()
            ban_job = ban_pool.submit(ban_update, angel)
        # headlines: every RSS_GAP seconds in their own thread; results join the news at the next news round
        if time.time() - rss_at >= RSS_GAP and (rss_job is None or rss_job.done()):
            rss_at = time.time()
            rss_job = rss_pool.submit(rss_update, news.fo)
        ready_items = []
        if rss_job is not None and rss_job.done() and not getattr(rss_job, 'taken', False):
            rss_job.taken = True
            got = rss_job.result()
            if got is not None:
                news.ok['web'] = now.strftime('%Y-%m-%d %H:%M')
                ready_items += got
        for j in [j for j in spike_jobs if j.done()]:
            spike_jobs.remove(j)
            ready_items += j.result()
        if ready_items:
            n0 = len(news.items)
            tell_sales(news, ready_items, now)
            for x in ready_items:
                news.put(x, now)
            if len(news.items) > n0:
                next_news = 0          # show new headlines at once
        if time.time() >= next_news:
            next_news = time.time() + NEWS_GAP
            try:
                added = news.update(nse, now)
                try:
                    start_updates(news, now, told)
                except Exception as ex:  # noqa: BLE001
                    log('business updates:', repr(ex)[:120])
                save(NEWS_D, news.delta(now))
                save(NEWS_CRIT, news.critical(now))
                if time.time() - news_full_at >= NEWS_FULL_GAP:
                    news_full_at = time.time()
                    save(NEWS, news.dump(now))
                log('news: +%d (%d kept)' % (added, len(news.items)), news.ok)
                if test:
                    web = [x for x in news.items.values() if x['c'] == 'mkt']
                    log('web headlines kept: %d, newest %s' % (len(web), max((x['t'] for x in web), default='-')))
                show = os.environ.get('SHOW', '').strip().upper()
                if test and show:     # find one script's news and Market Eye events (testing)
                    for x in sorted(news.items.values(), key=lambda x: x['t']):
                        if show in (x['s'] + ' ' + x['n'] + ' ' + x['h']).upper():
                            print('  SHOW news', x['t'], 'seen', x.get('a'), x['src'], x['s'] or '-', x['n'][:30], x['c'], 'routine' if x['z'] else '', x['h'][:160])
                    for e in eye.ev:
                        if show in e[1]:
                            print('  SHOW eye', e)
                if test:
                    for x in sorted(news.items.values(), key=lambda x: x['t'], reverse=True)[:6]:
                        print('   ', x['t'], x['src'], x['s'] or x['n'][:20], x['c'], x['z'], x['h'][:110])
                    log('news sizes (bytes): full %d, update %d' % tuple(
                        len(json.dumps(x, separators=(',', ':'), ensure_ascii=False).encode()) for x in (news.dump(now), news.delta(now))))
            except Exception as ex:  # noqa: BLE001
                log('news failed:', repr(ex)[:200])
        time.sleep(max(1, min(next_eye, next_news) - time.time()))
    now = now_ist()
    if eye.q and writer:
        save(EYE, eye.dump(now))
        save(EYE_Q, eye.prices(now))
        save(EYE_ST, {'day': eye.day, 'st': eye.st})
    save(NEWS, news.dump(now))
    log('live window over')


if __name__ == '__main__':
    main()
