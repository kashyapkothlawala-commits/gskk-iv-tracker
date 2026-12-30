"""MCX IV Cycle (docs/mcx.html#iv): in which months and dates the IV of a commodity rose or fell in most of the past years.

MCX options are young and nobody gives their old IV, so the past comes from the US, which MCX follows:
  CRUDEOIL  OVX, GOLD  GVZ, SILVER  VXSLV: the 30-day implied volatility indices of Cboe (options on USO, GLD, SLV). They always
            look 30 days ahead, so a change of expiry month is not in them. Silver starts in March 2011.
  NATURALGAS, COPPER  no free IV history exists. kind 'hv' = how much the US future really moved in the last 20 trading days
            (yearly %), from the same candles as build_mcx.py. This is NOT an IV and the page says so.
own = the real ATM IV of the MCX options themselves, one reading per session from Angel One, saved from now on.

Private bucket 'owner', not in page_of_file (supabase/setup.sql part 11), so only the admin can read it:
  mcx_iv.json {"v", "s": {name: {"kind": "iv" / "hv", "src", "d": [first day since 1970, then gaps], "x": [value x 10]}},
               "own": {name: [[date, IV, option expiry], ...]}}
"""
import csv
import datetime as dt
import io
import json
import math
import time

import numpy as np
import requests

INDEX = {'CRUDEOIL': 'OVX', 'GOLD': 'GVZ', 'SILVER': 'VXSLV'}
FILE = 'mcx_iv.json'
YEARS = 17                      # the page uses the last 15; one more for periods over the new year
HV = 20
EPOCH = dt.date(1970, 1, 1)
MIN_LEFT = 7                    # calendar days an MCX option must still run
RATE = 0.065


def read_csv(text):
    """{day: value} from the CSV of FRED (date, value; a holiday has no value)"""
    out = {}
    for r in csv.reader(io.StringIO(text)):
        try:
            d, v = dt.date.fromisoformat(r[0]).isoformat(), float(r[1])
        except (ValueError, IndexError):
            continue
        if 1 < v < 500:
            out[d] = v
    return out


def index_days(name):
    """[(day, IV)] of a Cboe index, oldest first: FRED, and Yahoo for the days FRED does not have (silver since February 2022)"""
    from build_mcx import candles
    out = {}
    try:
        out = {r[0]: r[4] for r in candles('^' + name)}
    except RuntimeError as e:
        print('mcx iv:', e)
    for i in range(3):
        try:
            r = requests.get('https://fred.stlouisfed.org/graph/fredgraph.csv?id=%sCLS' % name, timeout=60)
            if r.status_code == 200:
                out.update(read_csv(r.text))
                break
        except requests.RequestException:
            pass
        time.sleep(4 * (i + 1))
    return sorted(out.items())


def hv(mv):
    """[(day, yearly % movement of the last HV trading days)] from moves() of build_mcx.py"""
    r = np.log1p(np.array([m[1] for m in mv]) / 100)
    return [(mv[i][0], float(r[i - HV + 1:i + 1].std(ddof=1) * math.sqrt(252) * 100)) for i in range(HV - 1, len(r))]


def pack(days, kind, src):
    first = '%d-01-01' % (int(days[-1][0][:4]) - YEARS)
    days = [x for x in days if x[0] >= first]
    n = [(dt.date.fromisoformat(d) - EPOCH).days for d, _ in days]
    return {'kind': kind, 'src': src, 'd': [n[0]] + [b - a for a, b in zip(n, n[1:])], 'x': [round(10 * v) for _, v in days]}


def past(data, old=None):
    """the series of every commodity; data = {name: moves()} of build_mcx.py. One that cannot be read today keeps its old series"""
    out = {}
    for name, mv in data.items():
        ix = INDEX.get(name)
        if not ix:
            out[name] = pack(hv(mv), 'hv', 'US future')
            continue
        days = index_days(ix)
        new, was = pack(days, 'iv', ix) if days else None, (old or {}).get(name)
        # one of the two sources did not answer: the old, longer series stays
        if new and len(days) > 1500 and (not was or len(new['d']) > 0.98 * len(was['d'])):
            out[name] = new
        elif was:
            out[name] = was
        print('mcx iv: %s %s %d days%s' % (name, ix, len(days), ', %s to %s' % (days[0][0], days[-1][0]) if days else ''))
    return out


def black(cp, f, k, t, v):
    d1 = math.log(f / k) / (v * math.sqrt(t)) + v * math.sqrt(t) / 2
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    a, b = n(d1), n(d1 - v * math.sqrt(t))
    return math.exp(-RATE * t) * (f * a - k * b if cp == 'CE' else k * (1 - b) - f * (1 - a))


def implied(cp, price, f, k, t):
    """IV in % of an option on a future, or None when no IV gives this price"""
    lo, hi = 0.01, 4.0
    if not black(cp, f, k, t, lo) < price < black(cp, f, k, t, hi):
        return None
    for _ in range(60):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if black(cp, f, k, t, m) < price else (lo, m)
    return 50 * (lo + hi)


def contracts(master, names, today):
    """{name: (option expiry, future's token, {strike as in the list: {'CE': token, 'PE': token}})}: the first expiry with MIN_LEFT days"""
    fut, opt = {}, {}
    for r in master:
        if r.get('exch_seg') != 'MCX' or r.get('name') not in names or r.get('instrumenttype') not in ('FUTCOM', 'OPTFUT'):
            continue
        try:
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
        except (KeyError, ValueError):
            continue
        if r['instrumenttype'] == 'FUTCOM':
            fut.setdefault(r['name'], {})[e] = r['token']
        elif (e - today).days >= MIN_LEFT and r['symbol'][-2:] in ('CE', 'PE'):
            opt.setdefault(r['name'], {}).setdefault(e, {}).setdefault(float(r['strike']), {})[r['symbol'][-2:]] = r['token']
    out = {}
    for n, x in opt.items():
        e = min(x)
        under = [f for f in fut.get(n, {}) if f >= e]           # an MCX option turns into the future that ends next
        if under:
            out[n] = e, fut[n][min(under)], x[e]
    return out


def own_iv(names):
    """{name: [session, ATM IV, option expiry]} of the last MCX session, from the last trades. Prices are not kept or printed"""
    from fetch_iv import IST, SCRIP_MASTER, Angel, parse_time
    now = dt.datetime.now(IST)
    live = now.weekday() < 5 and now.hour >= 9                   # a session is running: its close is not known yet
    if live:
        return {}
    api, out = Angel(), {}
    api.login()
    for n, (e, ft, strikes) in contracts(requests.get(SCRIP_MASTER, timeout=120).json(), names, now.date()).items():
        f = api.full({'MCX': [ft]}).get(ft)
        when = parse_time((f or {}).get('exchTradeTime') or (f or {}).get('lastTradeTime') or '')
        if not when or not f.get('ltp'):
            print('mcx iv: no future of', n)
            continue
        price, day = float(f['ltp']), when.date()
        t = (e - day).days / 365
        both = sorted(k for k, v in strikes.items() if len(v) == 2)
        if not both:
            continue
        sc = min((100, 1, 10000), key=lambda x: abs(math.log(both[len(both) // 2] / x / price)))        # the list may have paise
        for raw in sorted(both, key=lambda k: abs(k / sc - price))[:3]:
            k, q = raw / sc, api.full({'MCX': list(strikes[raw].values())})
            iv = []
            for cp, tok in strikes[raw].items():
                x = q.get(tok) or {}
                w = parse_time(x.get('exchTradeTime') or x.get('lastTradeTime') or '')
                if w and w.date() == day and float(x.get('tradeVolume') or 0) > 0:
                    iv.append(implied(cp, float(x['ltp']), price, k, t))
            # both sides traded in this session and agree: together they cancel a small time gap to the future's last trade
            if len(iv) == 2 and all(iv) and max(iv) < 1.35 * min(iv):
                out[n] = [day.isoformat(), round(sum(iv) / 2, 1), e.isoformat()]
                break
        else:
            print('mcx iv: no traded ATM call and put of', n)
    return out


def build(data, old):
    """the file, from the old one"""
    try:
        new = own_iv(set(data))
    except Exception as e:  # noqa: BLE001
        print('mcx iv: no MCX options today', type(e).__name__)
        new = {}
    own = old.get('own') or {}
    for n, x in new.items():
        own[n] = sorted([r for r in own.get(n, []) if r[0] != x[0]] + [x])
    print('mcx iv: MCX options read', {n: x[0] for n, x in new.items()})
    return {'v': int(time.time()), 's': past(data, old.get('s')), 'own': own}


def save(b, data):
    # the MCX readings cannot be made again: when the file exists but cannot be read, stop instead of starting a new one
    old = json.loads(b.download(FILE)) if any(f['name'] == FILE for f in b.list()) else {}
    x = build(data, old)
    b.upload(FILE, json.dumps(x, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('mcx iv: saved', sorted(x['s']))
