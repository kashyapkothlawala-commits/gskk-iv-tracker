"""Fetch ATM IV of every NSE F&O script from Angel One SmartAPI and save it.

Runs once per slot (9:30, 10:30, 11:30, 12:00, 12:30 ... 14:30, 15:25 IST) from GitHub Actions.
Credentials come only from environment variables (GitHub Secrets):
  ANGEL_API_KEY, ANGEL_CLIENT_CODE, ANGEL_PIN, ANGEL_TOTP_SECRET

ATM IV = average of CE and PE implied volatility at the strike nearest to the
spot price, but only when that strike really trades (see pick_liquid): if the ATM
CE / PE has no volume, a wide bid-ask gap or a last trade older than 10 minutes,
the most traded liquid strike next to it is used instead, and the reading is
marked ('q' series: A = ATM, F = nearby strike used, L = nothing liquid nearby). Current-month expiry; in the last 15 days before expiry the
next month is saved too, and on expiry day only the next month is used.
"""
import datetime as dt
import json
import math
import os
import sys
import time
from collections import defaultdict

import re

import pyotp
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYM_DIR = os.path.join(ROOT, 'docs', 'data', 'sym')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BASE = 'https://apiconnect.angelone.in'
SCRIP_MASTER = 'https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json'
DRY_RUN = bool(os.environ.get('DRY_RUN'))  # test: print only, save nothing
NEXT_DAYS = int(os.environ.get('NEXT_DAYS', '15'))   # calendar days before the current-month expiry
SLOTS = ['09:30', '10:30', '11:30', '12:00', '12:30', '13:30', '14:30', '15:25']
INDEX_TOKENS = {'NIFTY': '99926000', 'BANKNIFTY': '99926009'}
# other NSE index options: spot token looked up in the scrip master by the index name
NSE_INDEX_NAMES = {'FINNIFTY': 'Nifty Fin Service', 'MIDCPNIFTY': 'NIFTY MID SELECT', 'NIFTYNXT50': 'Nifty Next 50'}
# BSE index options (BFO). Angel's option greeks are NSE only, so their IV is worked out here
# with Black-Scholes from the ATM CE / PE price.
BSE_INDEX = ('SENSEX', 'BANKEX')
RATE = float(os.environ.get('IV_RATE', '0.065'))
VIX_TOKEN = '99926017'
# liquidity rules for the strike whose IV is saved
LIQ_MAX_AGE_MIN = float(os.environ.get('LIQ_MAX_AGE_MIN', '10'))   # last trade not older than this
LIQ_MAX_SPREAD = float(os.environ.get('LIQ_MAX_SPREAD', '0.10'))   # (ask - bid) / mid at most 10 %
LIQ_MIN_SPREAD_RS = 0.25        # a gap of 25 paise is always fine (cheap options)
LIQ_SIDE = 2                    # look this many strikes each side of ATM
GREEK_GAP = float(os.environ.get('GREEK_GAP_SEC', '1.05'))  # time between optionGreek calls (API rate limit)
QUOTE_GAP = float(os.environ.get('QUOTE_GAP_SEC', '0.4'))   # time between quote calls (the OI snapshot uses the same)


def safe(sym):
    return re.sub(r'[^A-Z0-9_-]', '_', sym)


class Angel:
    def __init__(self):
        self.s = requests.Session()
        self.last = {}   # kind -> time the last call of that kind started
        self.key = os.environ['ANGEL_API_KEY']
        self.headers = {
            'Content-Type': 'application/json', 'Accept': 'application/json',
            'X-UserType': 'USER', 'X-SourceID': 'WEB', 'X-ClientLocalIP': '127.0.0.1',
            'X-ClientPublicIP': '127.0.0.1', 'X-MACAddress': '00:00:00:00:00:00',
            'X-PrivateKey': self.key,
        }

    def login(self, tries=4):
        # a TOTP code read at the end of its 30 s window, or a short Angel outage, fails a login: try again with a fresh code
        r = {}
        for i in range(tries):
            body = {'clientcode': os.environ['ANGEL_CLIENT_CODE'], 'password': os.environ['ANGEL_PIN'],
                    'totp': pyotp.TOTP(os.environ['ANGEL_TOTP_SECRET']).now()}
            r = self.post('/rest/auth/angelbroking/user/v1/loginByPassword', body, auth=False)
            tok = (r.get('data') or {}).get('jwtToken')
            if tok:
                self.headers['Authorization'] = 'Bearer ' + tok
                self.jwt = tok
                self.feed_token = (r.get('data') or {}).get('feedToken')   # for the live price WebSocket (live_stream.py)
                return
            print('Angel login failed (try %d): %s' % (i + 1, str(r.get('message') or r)[:200]))
            time.sleep(35)
        raise RuntimeError('Angel login failed: %s' % str(r.get('message') or r)[:200])

    def pace(self, kind, gap):
        """wait until `gap` seconds have passed since the last call of this kind started, so the
        time the call itself takes counts towards the gap (faster than sleeping after each call)"""
        t = self.last.get(kind)
        if t is not None:
            left = gap - (time.monotonic() - t)
            if left > 0:
                time.sleep(left)
        self.last[kind] = time.monotonic()

    def post(self, path, body, auth=True, tries=4):
        data = {'status': False, 'message': 'no answer'}
        for i in range(tries):
            try:
                resp = self.s.post(BASE + path, json=body, headers=self.headers, timeout=30)
            except requests.RequestException as e:   # dropped connection / timeout: wait and try again
                data = {'status': False, 'message': type(e).__name__}
                time.sleep(3 * (i + 1))
                continue
            try:
                data = resp.json()
            except ValueError:
                data = {'status': False, 'message': resp.text[:200]}
            if data.get('status'):
                return data
            if resp.status_code == 403 or 'rate' in str(data.get('message', '')).lower() or 'access denied' in str(data).lower():
                time.sleep(2 * (i + 1))
                continue
            return data
        return data

    def ltp(self, exchange_tokens):
        """exchange_tokens: {'NSE': [...]} -> {token: ltp}"""
        out = {}
        flat = [(ex, t) for ex, ts in exchange_tokens.items() for t in ts]
        for i in range(0, len(flat), 50):
            chunk = defaultdict(list)
            for ex, t in flat[i:i + 50]:
                chunk[ex].append(t)
            self.pace('quote', QUOTE_GAP)
            r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'LTP', 'exchangeTokens': chunk})
            for row in (r.get('data') or {}).get('fetched', []):
                out[str(row['symbolToken'])] = float(row['ltp'])
        return out

    def full(self, exchange_tokens, gap=QUOTE_GAP):
        """FULL quotes (ltp, close, OI, volume ...) in batches of 50 -> {token: row}"""
        out = {}
        flat = [(ex, t) for ex, ts in exchange_tokens.items() for t in ts]
        for i in range(0, len(flat), 50):
            chunk = defaultdict(list)
            for ex, t in flat[i:i + 50]:
                chunk[ex].append(t)
            self.pace('quote', gap)
            r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'FULL', 'exchangeTokens': chunk})
            for row in (r.get('data') or {}).get('fetched', []):
                out[str(row['symbolToken'])] = row
        return out

    def full_quote(self, exchange, token):
        self.pace('quote', QUOTE_GAP)
        r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'FULL', 'exchangeTokens': {exchange: [token]}})
        rows = (r.get('data') or {}).get('fetched') or []
        return rows[0] if rows else None

    def greeks(self, name, expiry):
        self.pace('greek', GREEK_GAP)
        r = self.post('/rest/secure/angelbroking/marketData/v1/optionGreek', {'name': name, 'expirydate': expiry})
        return r.get('data') or []


def load_master():
    rows = requests.get(SCRIP_MASTER, timeout=120).json()
    today = dt.datetime.now(IST).date()
    expiries = defaultdict(set)   # name -> monthly option expiries
    opts = defaultdict(set)
    spot = {}                     # name -> NSE cash token
    eq = {}
    opt_tok = {}                  # (name, expiry, strike, 'CE'/'PE') -> NFO token
    lots = {}                     # name -> lot size (for the strategy builder)
    idx_tok = {}                  # index name -> NSE / BSE index token
    bfo = {'exp': defaultdict(set), 'tok': {}, 'spot': {}}   # SENSEX / BANKEX options
    fut_tok = {}                  # (name, expiry) -> NFO futures token (for OI buildup)
    for r in rows:
        seg, typ = r.get('exch_seg'), r.get('instrumenttype')
        if seg == 'NFO' and typ in ('OPTSTK', 'OPTIDX'):
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            if e >= today:
                opts[r['name']].add(e)
                try:
                    lots.setdefault(r['name'], int(float(r.get('lotsize') or 0)))
                except ValueError:
                    pass
                try:
                    k = round(float(r['strike']) / 100, 2)
                    opt_tok[(r['name'], e, k, r['symbol'][-2:])] = r['token']
                except (KeyError, ValueError):
                    pass
        elif seg == 'NFO' and typ in ('FUTSTK', 'FUTIDX'):
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            if e >= today:
                expiries[r['name']].add(e)   # futures expiries == monthly expiries
                fut_tok[(r['name'], e)] = r['token']
        elif seg == 'NSE' and r.get('symbol', '').endswith('-EQ'):
            eq[r['name']] = r['token']
        elif seg in ('NSE', 'BSE') and typ == 'AMXIDX':
            idx_tok[(seg, r.get('name', '').upper())] = r['token']
        elif seg == 'BFO' and r.get('name') in BSE_INDEX and typ in ('OPTIDX', 'FUTIDX'):
            try:
                e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            except (KeyError, ValueError):
                continue
            if e < today:
                continue
            if typ == 'FUTIDX':
                bfo['exp'][r['name']].add(e)   # futures expiries == monthly expiries
            else:
                try:
                    bfo['tok'][(r['name'], e, float(r['strike']), r['symbol'][-2:])] = r['token']   # raw strike, scaled below
                except (KeyError, ValueError):
                    pass
    names = sorted(n for n in opts if n in expiries)
    for n in names:
        spot[n] = INDEX_TOKENS.get(n) or idx_tok.get(('NSE', NSE_INDEX_NAMES.get(n, '').upper())) or eq.get(n)
    for n in BSE_INDEX:
        bfo['spot'][n] = idx_tok.get(('BSE', n))
    load_master.bfo = bfo
    return names, expiries, spot, opt_tok, lots, fut_tok


def parse_feed_day(v):
    for fmt in ('%d-%b-%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return dt.datetime.strptime(str(v)[:20].strip(), fmt).date()
        except ValueError:
            pass
    return None


def weekdays_between(a, b):
    """trading-ish days after a up to and including b (weekends skipped)."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def pick_expiries(monthly, today):
    """Rule (as in the Excel):
    - normally: current month only
    - last NEXT_DAYS calendar days (15) before expiry: current month (main) + next month (extra)
    - on expiry day: next month only
    returns (main_expiry, extra_next_expiry_or_None)"""
    ms = sorted(e for e in monthly if e >= today)
    if not ms:
        return None, None
    cur = ms[0]
    nxt = ms[1] if len(ms) > 1 else None
    if cur == today:
        return nxt, None
    if nxt and (cur - today).days <= NEXT_DAYS:
        return cur, nxt
    return cur, None


def atm_iv(chain, spot_price):
    by_strike = defaultdict(dict)
    for g in chain:
        try:
            iv = float(g['impliedVolatility'])
            k = float(g['strikePrice'])
        except (KeyError, TypeError, ValueError):
            continue
        if iv > 0:
            by_strike[k][g.get('optionType', '')[:2].upper()] = iv
    if not by_strike:
        return None, None
    if spot_price is None:  # fall back: strike whose CE delta is closest to 0.5
        best = min(chain, key=lambda g: abs(abs(float(g.get('delta') or 0)) - 0.5))
        strike = float(best['strikePrice'])
    else:
        strike = min(by_strike, key=lambda k: abs(k - spot_price))
    ivs = list(by_strike[strike].values())
    v = sum(ivs) / len(ivs)
    if v < 3:   # API gave a fraction, convert to percent
        v *= 100
    return round(v, 2), strike


def bs_price(cp, s, k, t, v, r=RATE):
    if t <= 0 or v <= 0:
        return max(0.0, (s - k) if cp == 'CE' else (k - s))
    d1 = (math.log(s / k) + (r + v * v / 2) * t) / (v * math.sqrt(t))
    d2 = d1 - v * math.sqrt(t)
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    return s * n(d1) - k * math.exp(-r * t) * n(d2) if cp == 'CE' else k * math.exp(-r * t) * n(-d2) - s * n(-d1)


def bs_iv(cp, price, s, k, t):
    """implied volatility in % by bisection, None if the price is outside what any IV can give"""
    lo, hi = 0.01, 3.0
    if not (bs_price(cp, s, k, t, lo) < price < bs_price(cp, s, k, t, hi)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if bs_price(cp, s, k, t, mid) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2 * 100


def bse_index_iv(api, ts, today, now):
    """SENSEX / BANKEX ATM IV (CE + PE average) from BFO option prices. Never stops the NSE run."""
    bfo = getattr(load_master, 'bfo', None)
    if not bfo:
        return 0
    spots = api.ltp({'BSE': [t for t in bfo['spot'].values() if t]})
    saved = 0
    for n in BSE_INDEX:
        sp = spots.get(bfo['spot'].get(n) or '')
        exp, nxt = pick_expiries(bfo['exp'][n], today)
        if not sp or not exp:
            print('no BSE index data for', n); continue
        save(n, ts, round(sp, 2), 'px')
        for key, e in (('iv', exp), ('nx', nxt)):
            if not e:
                continue
            raw = sorted({k for (m, x, k, _c) in bfo['tok'] if m == n and x == e})
            if not raw:
                continue
            # strikes in the master are in paise for NFO; pick the scale that puts the strikes around the spot
            sc = min((100, 1, 10000), key=lambda f: abs(math.log(max(raw[len(raw) // 2] / f, 1e-9) / sp)))
            kr = min(raw, key=lambda x: abs(x / sc - sp))
            k = kr / sc
            ce, pe = bfo['tok'].get((n, e, kr, 'CE')), bfo['tok'].get((n, e, kr, 'PE'))
            px = api.ltp({'BFO': [t for t in (ce, pe) if t]})
            close = dt.datetime.combine(e, dt.time(15, 30), tzinfo=IST)
            t = max((close - now).total_seconds(), 60) / (365 * 86400)
            ivs = [v for v in (bs_iv('CE', px.get(ce or ''), sp, k, t) if px.get(ce or '') else None,
                               bs_iv('PE', px.get(pe or ''), sp, k, t) if px.get(pe or '') else None) if v]
            if ivs:
                save(n, ts, round(sum(ivs) / len(ivs), 2), key)
                saved += key == 'iv'
            if key == 'iv' and px.get(ce or '') and px.get(pe or ''):
                save(n, ts, round(px[ce] + px[pe], 2), 'st')
    return saved


LATE_OK = int(os.environ.get('LATE_OK_MIN', '15'))   # a slot may still be saved this many minutes after its time
EARLY_MAX = int(os.environ.get('EARLY_MAX_MIN', '70'))   # a run may start this many minutes before its slot (and wait)


def mins(s):
    h, m = map(int, s.split(':'))
    return h * 60 + m


def slots_done(today):
    """slots already saved today (NIFTY's reading), so a second run for the same slot does nothing"""
    try:
        with open(os.path.join(SYM_DIR, 'NIFTY.json')) as f:
            iv = json.load(f).get('iv', [])
    except Exception:
        return set()
    day = today.isoformat()
    return {ts[11:16] for ts, _ in iv if ts[:10] == day}


def current_slot(now):
    """the first slot of today that is not saved yet and is due: from EARLY_MAX minutes before its time
    (the run waits) to LATE_OK minutes after it. Each run starts the next one (next_run.py), and the
    cron triggers are a backup; a run that finds its slot already saved moves on to the next slot."""
    forced = os.environ.get('SLOT')
    if forced:
        return forced
    n = mins(now.strftime('%H:%M'))
    done = set() if DRY_RUN else slots_done(now.date())
    for s in SLOTS:
        if s in done or n > mins(s) + LATE_OK:
            continue
        return s if mins(s) - n <= EARLY_MAX else None
    return None


def wait_until(slot, before=0):
    """sleep until `before` seconds ahead of the slot time"""
    now = dt.datetime.now(IST)
    h, m = map(int, slot.split(':'))
    target = now.replace(hour=h, minute=m, second=0, microsecond=0)
    secs = (target - now).total_seconds() - before
    if 0 < secs <= EARLY_MAX * 60 + 60:
        print('waiting %.0f s for %s' % (secs, slot))
        time.sleep(secs)


def parse_time(v):
    for fmt in ('%d-%b-%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return dt.datetime.strptime(str(v)[:20].strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            pass
    return None


def liquid(q, now):
    """(ok, volume, why) for one option FULL quote"""
    if not q:
        return False, 0, 'no quote'
    vol = float(q.get('tradeVolume') or 0)
    if vol <= 0:
        return False, 0, 'no volume'
    t = parse_time(q.get('exchTradeTime') or q.get('lastTradeTime'))
    if t and (now - t).total_seconds() > LIQ_MAX_AGE_MIN * 60:
        return False, vol, 'last trade %d min ago' % ((now - t).total_seconds() // 60)
    dep = q.get('depth') or {}
    try:
        bid = float((dep.get('buy') or [{}])[0].get('price') or 0)
        ask = float((dep.get('sell') or [{}])[0].get('price') or 0)
    except (TypeError, ValueError, IndexError, AttributeError):
        bid = ask = 0
    if bid > 0 and ask > 0:
        gap, mid = ask - bid, (ask + bid) / 2
        if gap > max(LIQ_MAX_SPREAD * mid, LIQ_MIN_SPREAD_RS):
            return False, vol, 'bid-ask gap %.0f%%' % (100 * gap / mid)
    elif ask <= 0 or bid <= 0:
        return False, vol, 'no buyer or no seller'
    return True, vol, ''


def strike_ivs(chain):
    """{strike: {'CE': iv%, 'PE': iv%}} from the option greeks"""
    out = defaultdict(dict)
    for g in chain:
        try:
            iv, k = float(g['impliedVolatility']), float(g['strikePrice'])
        except (KeyError, TypeError, ValueError):
            continue
        if iv > 0:
            out[k][g.get('optionType', '')[:2].upper()] = iv * 100 if iv < 3 else iv
    return out


def pick_liquid(ivs, atm_k, n, e, opt_tok, quotes, now):
    """strike to take the IV from: the ATM strike if both CE and PE trade properly, else the
    liquid strike with the most volume within LIQ_SIDE strikes of ATM (round figure strikes
    usually win because most trading happens there). Returns (iv, strike, flag, note)."""
    ks = sorted(k for k in ivs if len(ivs[k]) == 2)
    if atm_k not in ks:
        ks = sorted(set(ks) | {atm_k})
    i = ks.index(atm_k)
    cand = ks[max(0, i - LIQ_SIDE): i + LIQ_SIDE + 1]
    info = {}
    for k in cand:
        ce, pe = opt_tok.get((n, e, round(k, 2), 'CE')), opt_tok.get((n, e, round(k, 2), 'PE'))
        (oc, vc, wc), (op, vp, wp) = liquid(quotes.get(ce or ''), now), liquid(quotes.get(pe or ''), now)
        info[k] = (oc and op, vc + vp, wc or wp)
    avg = lambda k: round(sum(ivs[k].values()) / len(ivs[k]), 2) if ivs.get(k) else None
    if info.get(atm_k, (False,))[0] and avg(atm_k):
        return avg(atm_k), atm_k, 'A', ''
    good = [k for k in cand if info[k][0] and avg(k) and len(ivs[k]) == 2]
    if good:
        k = max(good, key=lambda k: (info[k][1], -abs(k - atm_k)))
        return avg(k), k, 'F', 'ATM %g: %s' % (atm_k, info.get(atm_k, (0, 0, 'no data'))[2])
    return avg(atm_k), atm_k, 'L', info.get(atm_k, (0, 0, 'no data'))[2]


PRICE_CHECK = float(os.environ.get('PRICE_CHECK', '0.30'))   # greeks IV this far (30 %) from the price IV is replaced


def price_iv(px, s, k, t, cp):
    """IV % that gives this option price (bs_iv above), None if no IV can give it"""
    try:
        return bs_iv(cp, px, s, k, t) if px and px > 0 and s and k and t > 0 else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def opt_price(q):
    """middle of the best bid / ask, else the last traded price"""
    dep = (q or {}).get('depth') or {}
    try:
        bid = float((dep.get('buy') or [{}])[0].get('price') or 0)
        ask = float((dep.get('sell') or [{}])[0].get('price') or 0)
    except (TypeError, ValueError, IndexError, AttributeError):
        bid = ask = 0
    if bid > 0 and ask > 0:
        return (bid + ask) / 2
    try:
        return float((q or {}).get('ltp') or 0)
    except (TypeError, ValueError):
        return 0


def price_check(iv, n, e, k, spot, opt_tok, quotes, now):
    """Angel's greeks IV is sometimes far off for a script (ICICILIFE: 55.9 while its CE / PE prices
    give 25). When both options of the strike trade properly, the IV is also worked out from their
    prices; if the two differ by more than PRICE_CHECK, the price IV is used. Returns (iv, note)."""
    if not iv or not spot:
        return iv, ''
    t = (dt.datetime.combine(e, dt.time(15, 30), IST) - now).total_seconds() / (365 * 86400)
    t = max(t, 0.5 / 365)
    out = []
    for cp in ('CE', 'PE'):
        q = quotes.get(opt_tok.get((n, e, round(k, 2), cp)) or '')
        if not liquid(q, now)[0]:
            return iv, ''
        v = price_iv(opt_price(q), spot, k, t, cp)
        if not v:
            return iv, ''
        out.append(v)
    piv = sum(out) / 2
    if 3 <= piv <= 250 and abs(iv / piv - 1) > PRICE_CHECK:
        return round(piv, 2), 'greeks %.2f, option prices %.2f (CE %.2f PE %.2f)' % (iv, piv, out[0], out[1])
    return iv, ''


def price_chain(api, n, e, spot, opt_tok):
    """Angel's option greeks can be empty for a script that is new in F&O (30-12-2026: LENSKART, GROWW ...).
    Then the IV is worked out from the option prices: the strikes around ATM whose CE and PE both trade
    properly, in the same form as api.greeks() gives. [] when nothing trades properly (no IV is saved)."""
    if not spot:
        return []
    ks = sorted({k for (m, x, k, _t) in opt_tok if m == n and x == e}, key=lambda k: abs(k - spot))[:2 * LIQ_SIDE + 1]
    tok = {(k, cp): opt_tok.get((n, e, k, cp)) for k in ks for cp in ('CE', 'PE')}
    q = api.full({'NFO': sorted(t for t in tok.values() if t)}) if any(tok.values()) else {}
    now = dt.datetime.now(IST)
    t = max((dt.datetime.combine(e, dt.time(15, 30), IST) - now).total_seconds() / (365 * 86400), 0.5 / 365)
    out = []
    for k in ks:
        two = []
        for cp in ('CE', 'PE'):
            r = q.get(tok[(k, cp)] or '')
            v = price_iv(opt_price(r), spot, k, t, cp) if liquid(r, now)[0] else None
            if v and 3 <= v <= 250:
                two.append({'strikePrice': k, 'optionType': cp, 'impliedVolatility': round(v, 2)})
        if len(two) == 2:
            out += two
    return out


def pick_volume(ivs, atm_k, n, e, opt_tok, quotes, now):
    """strike with the most traded volume (CE + PE) among the liquid strikes within LIQ_SIDE of ATM:
    used for the far month and for F&O ban scripts, where the ATM quotes often have a wide
    buyer / seller gap. Falls back to pick_liquid's 'L' (ATM, not liquid). Returns (iv, strike, flag, note)."""
    ks = sorted(set(k for k in ivs if len(ivs[k]) == 2) | {atm_k})
    i = ks.index(atm_k)
    cand = ks[max(0, i - LIQ_SIDE): i + LIQ_SIDE + 1]
    info = {}
    for k in cand:
        ce, pe = opt_tok.get((n, e, round(k, 2), 'CE')), opt_tok.get((n, e, round(k, 2), 'PE'))
        (oc, vc, wc), (op, vp, wp) = liquid(quotes.get(ce or ''), now), liquid(quotes.get(pe or ''), now)
        info[k] = (oc and op, vc + vp, wc or wp)
    avg = lambda k: round(sum(ivs[k].values()) / len(ivs[k]), 2) if ivs.get(k) and len(ivs[k]) == 2 else None
    good = [k for k in cand if info[k][0] and avg(k)]
    if good:
        k = max(good, key=lambda k: (info[k][1], -abs(k - atm_k)))
        return avg(k), k, 'A' if k == atm_k else 'F', '' if k == atm_k else 'most volume at %g (ATM %g)' % (k, atm_k)
    a = avg(atm_k) or (round(sum(ivs[atm_k].values()) / len(ivs[atm_k]), 2) if ivs.get(atm_k) else None)
    return a, atm_k, 'L', info.get(atm_k, (0, 0, 'no data'))[2]


def load_ban():
    """today's NSE F&O ban list (fetch_news.py writes it to news.json); empty if not known"""
    try:
        with open(os.path.join(os.path.dirname(SYM_DIR), 'news.json')) as f:
            b = json.load(f).get('ban') or {}
        return set(b.get('syms') or [])
    except (OSError, ValueError):
        return set()


def save_q(sym, ts, strike, flag):
    """which strike the IV came from and how liquid it was: [ts, strike, flag]"""
    if DRY_RUN:
        print('DRY q', sym, ts, strike, flag)
        return
    path = os.path.join(SYM_DIR, safe(sym) + '.json')
    if not os.path.exists(path):
        return
    with open(path) as f:
        data = json.load(f)
    data['q'] = sorted([p for p in data.get('q', []) if p[0] != ts] + [[ts, strike, flag]])
    with open(path, 'w') as f:
        json.dump(data, f, separators=(',', ':'))


F_JUMP = float(os.environ.get('F_JUMP', '0.20'))   # an 'F' reading this far (20 %) from the last good IV is marked 'L'


def recheck_fallback(sym, day):
    """An 'F' reading (ATM did not trade, IV taken from the strike next to it) that is more than F_JUMP
    away from the last good reading before it is marked 'L': the strike next to ATM is often thin too,
    and its quotes gave a wrong IV (BOSCHLTD 24-12-2026: 47.27 and 53.23 between ATM readings of about 37).
    'L' readings are already left out of Change, Min / Avg / Max, IVP, IV Rank, signals and the chart.
    Runs over all of the day's readings each time, so earlier readings of the day are checked too."""
    path = os.path.join(SYM_DIR, safe(sym) + '.json')
    if DRY_RUN or not os.path.exists(path):
        return []
    with open(path) as f:
        data = json.load(f)
    fl = {p[0]: p[2] for p in data.get('q', [])}
    last, odd = None, {}
    for t, v in data.get('iv', []):
        f = fl.get(t, '')
        if f == 'F' and t[:10] == day and last and v and abs(v / last - 1) > F_JUMP:
            odd[t] = (v, last)
            continue
        if f != 'L' and v:
            last = v
    if odd:
        data['q'] = [[p[0], p[1], 'L'] if p[0] in odd else p for p in data['q']]
        with open(path, 'w') as f:
            json.dump(data, f, separators=(',', ':'))
    return [(t, v, r) for t, (v, r) in sorted(odd.items())]


def save(sym, ts, iv, key='iv'):
    if DRY_RUN:
        print('DRY', sym, key, ts, iv)
        return
    """key 'iv' = main series, 'nx' = next-month series (expiry week only)"""
    path = os.path.join(SYM_DIR, safe(sym) + '.json')
    data = {'symbol': sym, 'iv': []}
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
    series = data.get(key, [])
    data[key] = sorted([p for p in series if p[0] != ts] + [[ts, iv]])
    with open(path, 'w') as f:
        json.dump(data, f, separators=(',', ':'))


def save_contracts(atm, opt_tok, lots, quotes, spot_tok, ts):
    """docs/data/contracts.json: lot size, strike gap, expiry and spot of every script
    (used by the strategy builder page)"""
    strikes = defaultdict(set)
    for (n, e, k, _t) in opt_tok:
        if n in atm and e == atm[n][0]:
            strikes[n].add(k)
    out = {}
    for n, (e, k) in atm.items():
        ks = sorted(strikes[n])
        near = sorted(ks, key=lambda x: abs(x - k))[:6]
        gaps = sorted({round(abs(a - b), 2) for a in near for b in near if a != b})
        out[n] = {'lot': lots.get(n) or None, 'gap': gaps[0] if gaps else None, 'exp': e.isoformat(),
                  'atm': k, 'px': quotes.get(spot_tok.get(n) or '')}
    if DRY_RUN:
        print('DRY contracts', len(out)); return
    with open(os.path.join(ROOT, 'docs', 'data', 'contracts.json'), 'w') as f:
        json.dump({'t': ts, 'c': out}, f, separators=(',', ':'))


def save_live_ohlc(api, spot_tok, ts):
    """today's Open / High / Low / last price / previous close of every F&O stock and index, so the
    Movement and Sector pages are live between the daily runs. Never stops the IV run."""
    try:
        tok = {t: n for n, t in spot_tok.items() if t}
        fq = api.full({'NSE': sorted(tok)})
        live = {}
        for t, r in fq.items():
            try:
                live[tok[t]] = [float(r['open']), float(r['high']), float(r['low']), float(r['ltp']), float(r['close'])]
            except (KeyError, TypeError, ValueError):
                continue
        print('live OHLC:', len(live))
        if live and not DRY_RUN:
            with open(os.path.join(os.path.dirname(SYM_DIR), 'live_ohlc.json'), 'w') as f:
                json.dump({'t': ts, 'q': live}, f, separators=(',', ':'))
    except Exception as ex:  # noqa: BLE001
        print('live OHLC failed:', repr(ex))


def early_push():
    """put the new IV and signals on the website at once; the workflow builds and uploads
    everything again (next expiry IV, OI, sheets) when the run ends. A failure here only means
    the IV shows a few minutes later."""
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    t = time.monotonic()
    try:
        for script, args in (('build_summary.py', []), ('build_signals.py', []), ('store.py', ['push'])):
            subprocess.run([sys.executable, os.path.join(here, script)] + args, check=True, timeout=300)
        print('early push done in %.0f s' % (time.monotonic() - t))
    except Exception as ex:  # noqa: BLE001
        print('early push failed (data goes up at the end of the run):', repr(ex))


def spot_strikes(no_iv, opt_tok, quotes, spot_tok):
    """{name: (expiry, strike nearest to the price)} for scripts without an IV: OI does not need one"""
    ks = defaultdict(set)
    for (n, e, k, _cp) in opt_tok:
        if no_iv.get(n) == e:
            ks[n].add(k)
    out = {}
    for n, s in ks.items():
        sp = quotes.get(spot_tok.get(n) or '')
        if sp:
            out[n] = (no_iv[n], min(s, key=lambda k: abs(k - sp)))
    return out


def main():
    now = dt.datetime.now(IST)
    if now.weekday() >= 5 and not os.environ.get('FORCE'):
        print('weekend, nothing to do'); return
    slot = current_slot(now)
    if not slot:
        print('no slot due now (done today: %s)' % (', '.join(sorted(slots_done(now.date()))) or '-')); return
    print('slot', slot)
    if '--wait' in sys.argv:
        # the workflow's own "Wait for the slot time" step: a run started early waits here, so the
        # fetch step shows only the real fetch (and its time limit catches a fetch that hangs)
        if not DRY_RUN:
            wait_until(slot, before=90)
        return
    # login and the scrip master are ready before the slot time, so fetching starts right at the slot
    api = Angel()
    api.login()
    names, monthly, spot_tok, opt_tok, lots, fut_tok = load_master()
    print('F&O names:', len(names))
    if not DRY_RUN:
        wait_until(slot)
    today = dt.datetime.now(IST).date()
    ts = '%s %s' % (today.isoformat(), slot)
    t0 = time.monotonic()

    quotes = api.ltp({'NSE': [t for t in spot_tok.values() if t]})
    vix = api.full_quote('NSE', VIX_TOKEN)
    if vix is None:
        print('could not read India VIX quote'); sys.exit(1)
    feed_day = parse_feed_day(vix.get('exchFeedTime'))
    if feed_day and feed_day != today and not os.environ.get('FORCE'):
        print('market closed today (last feed %s), skipping' % vix.get('exchFeedTime')); return
    save('INDIAVIX', ts, round(float(vix['ltp']), 2))

    ok = 0
    atm = {}   # name -> (expiry, strike) of the main series
    first_iv = {}  # name -> plain ATM IV (used if the liquidity check cannot run)
    chains = {}  # name -> option greeks of the main expiry (IV / delta per strike, for the option chain page)
    no_iv = {}   # name -> expiry of the scripts without an IV now; their option chain is still saved
    later = []   # (name, next expiry): read after the main IV is on the website
    for n in names:
        exp, nxt = pick_expiries(monthly[n], today)
        if not exp:
            continue
        if nxt:
            later.append((n, nxt))
        sp = quotes.get(spot_tok.get(n) or '')
        chain = api.greeks(n, exp.strftime('%d%b%Y').upper())
        iv, strike = atm_iv(chain, sp)
        if not iv:
            try:
                chain = price_chain(api, n, exp, sp, opt_tok)
                iv, strike = atm_iv(chain, sp)
            except Exception as ex:  # noqa: BLE001
                print('price IV failed:', n, repr(ex))
            if iv:
                print('IV from option prices (no greeks): %s %.2f at strike %g' % (n, iv, strike))
        if iv:   # saved after the liquidity check below
            atm[n] = (exp, strike)
            chains[n] = chain
            first_iv[n] = iv
        else:
            print('no IV for', n, exp)
            no_iv[n] = exp
    print('main expiry greeks: %d scripts in %.0f s' % (len(atm), time.monotonic() - t0))
    # liquidity check: FULL quotes (volume, bid / ask, last trade time) of the ATM strike and
    # LIQ_SIDE strikes each side, then the IV of the strike that really trades is saved
    oq, ivmap, fb = {}, {}, defaultdict(int)
    try:
        need = set()
        for n, (e, k) in atm.items():
            ivmap[n] = strike_ivs(chains[n])
            ks = sorted(set(x for x in ivmap[n] if len(ivmap[n][x]) == 2) | {k})
            i = ks.index(k)
            for x in ks[max(0, i - LIQ_SIDE): i + LIQ_SIDE + 1]:
                for cp in ('CE', 'PE'):
                    t = opt_tok.get((n, e, round(x, 2), cp))
                    if t:
                        need.add(t)
        oq = api.full({'NFO': sorted(need)})
    except Exception as ex:  # noqa: BLE001
        print('liquidity check failed, plain ATM IV saved:', repr(ex))
    qnow = dt.datetime.now(IST)
    ban = load_ban()
    if ban:
        print('F&O ban scripts (IV from the most traded strike):', ', '.join(sorted(ban)))
    for n, (e, k) in atm.items():
        if oq:
            pick = pick_volume if n in ban else pick_liquid   # F&O ban: buyer / seller gap at ATM, take the traded strike
            iv, used, flag, why = pick(ivmap[n], k, n, e, opt_tok, oq, qnow)
            iv, pnote = price_check(iv, n, e, used, quotes.get(spot_tok.get(n) or ''), opt_tok, oq, qnow)
            if pnote:
                fb['P'] += 1
                print('IV P: %s %s -> %.2f' % (n, pnote, iv))
        else:
            iv, used, flag, why = first_iv[n], k, '', ''
        if not iv:
            continue
        save(n, ts, iv, 'iv')
        ok += 1
        cp = (ivmap.get(n) or {}).get(used) or {}   # call and put IV of the strike used (Sector page popup)
        if cp.get('CE') and cp.get('PE'):
            save(n, ts, [round(cp['CE'], 2), round(cp['PE'], 2)], 'cp')
        if flag:
            save_q(n, ts, used, flag)
            fb[flag] += 1
        if flag != 'A' and why:
            print('IV %s: %s %s -> strike %g' % (flag, n, why, used))
    print('IV source: ATM %d, nearby strike %d, not liquid %d, greeks IV replaced by option price IV %d' % (fb['A'], fb['F'], fb['L'], fb['P']))
    day = ts[:10]
    for n in atm:
        for t, v, r in recheck_fallback(n, day):
            print('IV F->L: %s %s %.2f is %.0f%% away from the last good IV %.2f (thin strike next to ATM)'
                  % (n, t[11:16], v, 100 * abs(v / r - 1), r))
    # spot price and ATM straddle premium (CE + PE) of the main expiry
    want = {}
    for n, (e, k) in atm.items():
        ce, pe = opt_tok.get((n, e, round(k, 2), 'CE')), opt_tok.get((n, e, round(k, 2), 'PE'))
        if ce and pe:
            want[n] = (ce, pe)
    prem = {t: float(r['ltp']) for t, r in oq.items() if r.get('ltp') is not None}
    miss = [t for pair in want.values() for t in pair if t not in prem]
    if miss:
        prem.update(api.ltp({'NFO': miss}))
    for n in atm:
        sp = quotes.get(spot_tok.get(n) or '')
        if sp:
            save(n, ts, round(sp, 2), 'px')
        if n in want and want[n][0] in prem and want[n][1] in prem:
            save(n, ts, round(prem[want[n][0]] + prem[want[n][1]], 2), 'st')
    save_contracts(atm, opt_tok, lots, quotes, spot_tok, ts)
    save_live_ohlc(api, spot_tok, ts)
    try:
        ok_bse = bse_index_iv(api, ts, today, dt.datetime.now(IST))
        print('BSE index IV saved:', ok_bse)
    except Exception as ex:  # noqa: BLE001
        print('BSE index IV failed:', repr(ex))
    print('IV saved %.0f s after the slot fetch started' % (time.monotonic() - t0))
    if os.environ.get('EARLY_PUSH') and not DRY_RUN:
        early_push()
    try:   # today's prices of the hedged trades on the Next Month Decay page; takes 25 s at most
        import decay_live
        decay_live.collect(api, opt_tok, dry=DRY_RUN)
    except Exception as ex:  # noqa: BLE001
        print('decay live failed:', type(ex).__name__)
    # next-expiry IV (the 'nx' column), read after the main IV is already on the website
    # far month: ATM IV (nearest liquid strike when the ATM does not trade), and the most traded strike's
    # straddle (CE + PE) for the far-month JODI
    far = {}
    for n, e in later:
        chain = api.greeks(n, e.strftime('%d%b%Y').upper())
        sp = quotes.get(spot_tok.get(n) or '')
        iv, k = atm_iv(chain, sp)
        if not iv:
            try:
                chain = price_chain(api, n, e, sp, opt_tok)
                iv, k = atm_iv(chain, sp)
            except Exception as ex:  # noqa: BLE001
                print('far price IV failed:', n, repr(ex))
        if iv:
            far[n] = (e, k, strike_ivs(chain), iv)
        else:
            print('no IV for', n, e)
    fq = {}
    try:
        need = set()
        for n, (e, k, ivs, _) in far.items():
            ks = sorted(set(x for x in ivs if len(ivs[x]) == 2) | {k})
            i = ks.index(k)
            for x in ks[max(0, i - LIQ_SIDE): i + LIQ_SIDE + 1]:
                for cp in ('CE', 'PE'):
                    t = opt_tok.get((n, e, round(x, 2), cp))
                    if t:
                        need.add(t)
        fq = api.full({'NFO': sorted(need)}) if need else {}
    except Exception as ex:  # noqa: BLE001
        print('far month quotes failed, plain ATM IV saved:', repr(ex))
    fb, qnow = defaultdict(int), dt.datetime.now(IST)
    for n, (e, k, ivs, iv0) in far.items():
        # IV: the ATM strike when it trades properly, else the nearest well-traded strike (same rule as the
        # current month). The most traded strike moves from day to day, and its IV differs from the ATM IV
        # (skew), which made next-month IV jump between readings. The far-month JODI straddle keeps using
        # the most traded strike.
        iv, used, flag = (pick_liquid(ivs, k, n, e, opt_tok, fq, qnow)[:3]) if fq else (iv0, k, '')
        pv = pick_volume(ivs, k, n, e, opt_tok, fq, qnow) if fq else (None, used, '')
        sk = pv[1]
        if pv[0] and pv[2] != 'L':
            save(n, ts, [pv[0], sk], 'nxv')     # IV of the most traded strike, shown beside the ATM IV
        if fq:
            iv, pnote = price_check(iv, n, e, used, quotes.get(spot_tok.get(n) or ''), opt_tok, fq, qnow)
            if pnote:
                fb['P'] += 1
                print('far IV P: %s %s -> %.2f' % (n, pnote, iv))
        if not iv:
            continue
        save(n, ts, iv, 'nx')
        if flag:
            fb[flag] += 1
            save(n, ts, [used, flag], 'nxq')
        ce, pe = opt_tok.get((n, e, round(sk, 2), 'CE')), opt_tok.get((n, e, round(sk, 2), 'PE'))
        sp = quotes.get(spot_tok.get(n) or '')
        try:
            st = float(fq[ce]['ltp']) + float(fq[pe]['ltp'])
            if sp and st > 0:
                save(n, ts, round(st, 2), 'stx')
        except (KeyError, TypeError, ValueError):
            pass
    print('far month IV: %d scripts (ATM %d, nearby strike %d, not liquid %d, price IV used %d)' % (len(far), fb['A'], fb['F'], fb['L'], fb['P']))
    print('next expiry IV done %.0f s after start' % (time.monotonic() - t0))
    if not DRY_RUN or os.environ.get('OI_DRY'):
        try:   # option chain OI + futures OI buildup; a failure here never stops the IV run
            import oi_snapshot
            oi_snapshot.collect(api, ts, {**atm, **spot_strikes(no_iv, opt_tok, quotes, spot_tok)}, opt_tok, fut_tok, chains, quotes, spot_tok, dry=DRY_RUN)
        except Exception as ex:  # noqa: BLE001
            print('OI snapshot failed:', repr(ex))
    print('saved %d scripts for %s, straddles %d' % (ok, ts, len(want)))
    if ok == 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
