"""MCX Time Cycle and Gann dates (docs/mcx.html, docs/timecycle.html?mcx): NATURALGAS, CRUDEOIL, GOLD, SILVER, COPPER.

MCX prices follow the US future (in rupees, with the dollar rate in it), so tops, bottoms and past moves are taken from the
US future (Yahoo daily candles since 2000). The Gann dates are also made from the MCX candles of Angel One (5 years: the
contract of the current month comes with the older months joined to it), and the page has a switch. No price leaves this program: the files hold dates and % moves only, and
nothing here prints a price, because the Actions log is public.

A US candle of date D runs from 3:30 IST of D to about 2:30 IST of D+1. The MCX session of D is inside it, so D is the MCX date.
A turn made after MCX closes at night shows on MCX the next morning: read a date as "this day, give or take one".

Gann dates: the same rule as the W.D. Gann page (cycles.py): calendar days since the big tops / bottoms (60 trading days on
both sides), and two or more counts together from the small ones (20 days).
Files in the private bucket 'owner'. They are not in page_of_file (supabase/setup.sql part 11), so only the admin can read them:
  mcx_dates.json  the Gann dates and the seasonal weeks
  mcx_cycle.json, mcx_cycle.bin  like time_cycle.* (build_timecycle.py)
  mcx_iv.json     the IV Cycle (build_mcx_iv.py)
"""
import datetime as dt, json, sys, time
from zoneinfo import ZoneInfo

import numpy as np
import requests

from build_timecycle import STOP, pack_moves
from cycles import COUNTS, MAIN, pivots

US = {'NATURALGAS': 'NG=F', 'CRUDEOIL': 'CL=F', 'GOLD': 'GC=F', 'SILVER': 'SI=F', 'COPPER': 'HG=F'}
BIG, SMALL = 60, 20
AHEAD = 60                                           # calendar days of coming dates
SEASON, YEARS, SAME = 45, 15, 0.7                    # seasonal weeks: days ahead, past years, share in one direction
SHUT = {(1, 26), (8, 15), (10, 2), (12, 25)}         # MCX is shut the whole day; on other holidays the evening session runs


def candles(ticker, now=None):
    """[[date, o, h, l, c]] of the finished US sessions, oldest first"""
    now = now or dt.datetime.now(ZoneInfo('America/New_York'))
    open_day = (now + dt.timedelta(hours=7)).date().isoformat()      # the session of this date is not over (it ends at 17:00)
    for i in range(6):
        try:
            r = requests.get('https://query%d.finance.yahoo.com/v8/finance/chart/%s' % (1 + i % 2, ticker), timeout=60,
                             params={'period1': 0, 'period2': int(time.time()), 'interval': '1d'}, headers={'User-Agent': 'Mozilla/5.0'})
            x = r.json()['chart']['result'][0]
            break
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
            time.sleep(5 * (i + 1))
    else:
        raise RuntimeError('no candles for ' + ticker)
    q, out = x['indicators']['quote'][0], {}
    zone = ZoneInfo(x['meta'].get('exchangeTimezoneName') or 'America/New_York')
    for i, t in enumerate(x['timestamp']):
        d = dt.datetime.fromtimestamp(t, zone).date()
        v = [q[k][i] for k in ('open', 'high', 'low', 'close')]
        if None in v or d.weekday() > 4 or d.isoformat() >= open_day:
            continue
        o, h, l, c = v
        out[d.isoformat()] = [d.isoformat(), o, max(v), min(v), c]
    return [out[d] for d in sorted(out)]


def mcx_candles():
    """{name: [[date, o, h, l, c]]} of the finished MCX days of the last 5 years, from Angel One"""
    from fetch_iv import IST, SCRIP_MASTER, Angel
    today = dt.datetime.now(IST).date()
    near = {}
    for r in requests.get(SCRIP_MASTER, timeout=120).json():
        if r.get('exch_seg') == 'MCX' and r.get('instrumenttype') == 'FUTCOM' and r.get('name') in US:
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            if e >= today:
                near.setdefault(r['name'], []).append((e, r['token']))
    api, out = Angel(), {}
    api.login()
    for name, toks in near.items():
        for _, tok in sorted(toks)[:2]:
            for i in range(4):
                time.sleep(1 + 2 * i)
                x = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
                    'exchange': 'MCX', 'symboltoken': tok, 'interval': 'ONE_DAY',
                    'fromdate': '%s 09:00' % (today - dt.timedelta(days=1900)), 'todate': '%s 23:59' % today}, tries=1)
                if x.get('data'):
                    break
            rows = {c[0][:10]: [c[0][:10], *c[1:5]] for c in x.get('data') or [] if c[4]}
            rows = [rows[d] for d in sorted(rows) if d < today.isoformat() and dt.date.fromisoformat(d).weekday() < 5]
            if len(rows) > 800 and (today - dt.date.fromisoformat(rows[-1][0])).days < 8:
                out[name] = rows
                break
    return out


def rolls(name, days):
    """days on which the front month changed: the first day after the old contract ended. The jump between two contracts
    is not a move of the market. Metals are left out: their months are only a fraction of a % apart"""
    out = set()
    if name not in ('NATURALGAS', 'CRUDEOIL'):
        return out
    for y, m in sorted({(int(d[:4]), int(d[5:7])) for d in days}):
        first = dt.date(y, m, 1)
        if name == 'NATURALGAS':        # three trading days before the 1st of the next month
            end = (first + dt.timedelta(days=32)).replace(day=1).isoformat()
            old = [d for d in days if d < end][-3:]
        else:                           # crude: three trading days before the 25th (one more when the 25th is not a trading day)
            end = dt.date(y, m, 25).isoformat()
            old = [d for d in days if d < end][-(3 if end in days or end > days[-1] else 4):]
        if not old or days[-1] < end:   # the month is not over yet: counted from its end when it is
            continue
        out.add(next(d for d in days if d > old[0]))
    return out


def moves(rows, roll=()):
    """[(day, close, high, low)] in % from the previous close; a new contract or a long stop counts from its open"""
    out, prev, last = [], None, None
    for d, o, h, l, c in rows:
        if min(o, h, l, c) <= 0:        # crude oil below zero, April 2020: no % possible, the next day counts from its open
            prev, last = None, d
            continue
        if last:
            base = o if not prev or d in roll or (dt.date.fromisoformat(d) - dt.date.fromisoformat(last)).days > STOP else prev
            out.append((d, *(100 * (x / base - 1) for x in (c, h, l))))
        prev, last = c, d
    return out


def turns(rows):
    """{window: [(candle, 'T' or 'B')]}"""
    h, l = (np.array([r[k] for r in rows]) for k in (2, 3))
    return {w: [(i, 'T' if h[i] == h[i - w:i + w + 1].max() else 'B') for i, _ in pivots(h, l, w)] for w in (BIG, SMALL)}


def gann(days, tn, start, end):
    """{date: [[days, T/B/t/b, date of the top / bottom], ...]} for start <= date <= end. days = ISO dates of the candles,
    tn = turns() known by then"""
    out, big = {}, {i for i, _ in tn[BIG]}
    add = lambda d, v: out.setdefault(d.isoformat(), []).extend(v)
    for w, counts in ((BIG, sorted(set(COUNTS + MAIN))), (SMALL, COUNTS)):
        found = {}
        for i, who in tn[w]:
            if w == SMALL and i in big:
                continue
            p = dt.date.fromisoformat(days[i])
            for n in counts:
                d = p + dt.timedelta(days=n)
                if start <= d <= end:
                    found.setdefault(d, []).append([n, who if w == BIG else who.lower(), days[i]])
        for d, v in found.items():
            if w == BIG or len(v) + len(out.get(d.isoformat(), [])) >= 2:
                add(d, v)
    return out


def seasons(mv, today):
    """the weeks (7 calendar days, starting within SEASON days) that closed in the same direction in 70 %+ of the last
    15 years: [[first day, last day, years up, years down, average move %, usual share of up weeks %]], none overlapping"""
    ords = np.array([dt.date.fromisoformat(m[0]).toordinal() for m in mv])
    P = np.cumprod(np.r_[1, [1 + m[1] / 100 for m in mv]])
    all_up = np.mean(P[5:] > P[:-5])
    out = []
    for k in range(1, SEASON + 1):
        d, v = today + dt.timedelta(days=k), []
        for y in range(1, YEARS + 1):
            a = week(ords, P, d, d.year - y)
            if a is not None:
                v.append(a)
        up, dn = sum(x > 0 for x in v), sum(x < 0 for x in v)
        if len(v) >= 8 and max(up, dn) >= SAME * len(v):
            out.append([d, d + dt.timedelta(days=6), up, dn, round(float(np.mean(v)), 1), round(100 * float(all_up))])
    pick = []
    for x in sorted(out, key=lambda x: (-max(x[2], x[3]) / (x[2] + x[3]), -abs(x[4]))):
        if all(abs((x[0] - z[0]).days) >= 7 for z in pick):
            pick.append(x)
    return [[x[0].isoformat(), x[1].isoformat(), *x[2:]] for x in sorted(pick)]


def week(ords, P, d, y):
    """% move of the 7 calendar days from the date of d in year y, or None without data"""
    a = (d.replace(year=y) if (d.month, d.day) != (2, 29) else dt.date(y, 2, 28)).toordinal()
    i, j = np.searchsorted(ords, a), np.searchsorted(ords, a + 7)
    return 100 * float(P[j] / P[i] - 1) if ords[0] < a and a + 7 <= ords[-1] + 1 and j > i else None


def good_friday(y):
    a, b, c = y % 19, y // 100, y % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    n = h + k - 7 * m + 114
    return dt.date(y, n // 31, n % 31 + 1) - dt.timedelta(days=2)


def trade(d):
    """the MCX trading day of a date: itself, or the next one when MCX is shut"""
    while d.weekday() > 4 or (d.month, d.day) in SHUT or d == good_friday(d.year):
        d += dt.timedelta(days=1)
    return d


def dates(rows):
    """{'p': last tops / bottoms, 'd': [[date, MCX trading day, counts]]} of the next AHEAD days"""
    days = [r[0] for r in rows]
    last, tn, piv = dt.date.fromisoformat(days[-1]), turns(rows), {}
    found = gann(days, tn, last + dt.timedelta(days=1), last + dt.timedelta(days=AHEAD))
    for w in (BIG, SMALL):
        for i, who in tn[w]:
            piv[who if w == BIG else who.lower()] = days[i]
    return {'asof': days[-1], 'p': piv, 'd': [[d, trade(dt.date.fromisoformat(d)).isoformat(), v] for d, v in sorted(found.items())]}


def main():
    from paper_calls import storage
    q, data, asof = {}, {}, {}
    for name, ticker in US.items():
        rows = candles(ticker)
        days = [r[0] for r in rows]
        if len(rows) < 2000 or (dt.date.today() - dt.date.fromisoformat(days[-1])).days > 7:
            raise RuntimeError('%s: only %d candles, last %s' % (name, len(rows), days[-1]))      # keep the old files
        q[name] = dates(rows)
        data[name] = moves(rows, rolls(name, days))
        q[name]['c'] = seasons(data[name], dt.date.fromisoformat(days[-1]))
        asof[name] = days[-1]
        print('mcx: %s %d days, %s to %s, %d Gann dates' % (name, len(rows), days[0], days[-1], len(q[name]['d'])))
        time.sleep(1)
    blob, head = pack_moves(data)
    b = storage()
    if not b:
        print('mcx: no Supabase secrets, skipped')
        return
    try:
        m = {name: dates(rows) for name, rows in mcx_candles().items()}
    except Exception as e:  # noqa: BLE001
        print('mcx: no MCX candles', type(e).__name__)
        m = {}
    if len(m) < len(US) and any(f['name'] == 'mcx_dates.json' for f in b.list()):       # one without candles today keeps its dates
        m = {**(json.loads(b.download('mcx_dates.json')).get('m') or {}), **m}
    print('mcx: dates from MCX candles', {n: (x['asof'], len(x['d'])) for n, x in m.items()})
    opts = lambda t: {'content-type': t, 'upsert': 'true', 'cache-control': '0'}
    js = lambda x: json.dumps(x, separators=(',', ':')).encode()
    b.upload('mcx_cycle.bin', blob, opts('application/octet-stream'))
    b.upload('mcx_cycle.json', js({'v': int(time.time()), 'asof': head['days'][-1]}), opts('application/json'))
    b.upload('mcx_dates.json', js({'asof': min(asof.values()), 'q': q, 'm': m}), opts('application/json'))
    print('mcx: saved, %d KB' % (len(blob) // 1024))
    from build_mcx_iv import save
    save(b, data)


if __name__ == '__main__':
    sys.exit(main())
