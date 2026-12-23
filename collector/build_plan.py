"""Today's plan -> plan.json in the private bucket 'owner' (page plan.html): one simple answer a day from data the site has.

Only the admin and the members with the "Today's Plan" tick can read it (supabase/setup.sql part 12), so it is never left
in docs/data, which every member can read. Without Supabase secrets it is written there (local use).

  mood    are options dear or cheap for the way stocks really move? The middle value over all quiet stocks of
          IV's estimate / real 20-day movement (the ratio of build_ivmove.py). In the week of expiry the
          next-month IV is used, because a few days before expiry the current-month IV says little.
            1.15 or more  sellers had the edge      1.00-1.15  a smaller one      below 1.00  none
  watch   the stocks whose options are the dearest / cheapest now
  avoid   F&O ban, result near, doubtful IV, the last days of a series, big events
  results what the ATM straddle costs now against how far the stock moved over its last results

India VIX, its 1- and 5-day change, the FII long share in index futures and its change were tested as well
(12 ways to split the days): none of them separated good from bad days in both halves, so they are not in the mood.
STATS is printed by backtest_plan.py (real NSE option closes, 2022-2026). The strategy calls are NOT in this file: they
have their own right, and the page adds them for those who may see them.
Runs after build_ivmove.py. All numbers are past statistics, not a prediction or advice.
"""
import bisect
import datetime as dt
import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import DATA, IST, dump, load_iv, load_json, load_px, load_results, next_expiry, r2  # noqa: E402
from build_traps import trading_days  # noqa: E402
import store  # noqa: E402

FILE = 'plan.json'
RANGE = 1.596 / math.sqrt(252)      # IV -> high-low range per day, as in build_ivmove.py
FULL, WEAK = 1.15, 1.0              # mood limits
DEAR, SELL, CHEAP = 1.3, 1.5, 0.9   # one stock
ODD = 0.5                           # below this one huge candle (demerger, crash) made the average, not the options
NEAR = 10                           # trading days: a result this near explains a high IV
MIN_LEFT = 7                        # calendar days to expiry: with fewer, the next month's IV is used
LAST = 4                            # weekdays to expiry: warn about the current month (the expiry week of build_signals.py)
SHOW = 15                           # results of the next trading days
OVER = 0.55                         # old result moves / option price: below this the buyer paid too much
FEW = 30                            # stocks needed for a mood

# backtest_plan.py, the BUYER of an ATM straddle: [2022-24, 2025-26], each [cases, won %, average % of the premium,
# 1 case in 20 gained more than this %]. The seller's result is the opposite. Before costs.
STATS = {
    'dear': [[425, 29.9, -4.4, 12.3], [166, 22.9, -4.3, 15.8]],                 # mood, days, held 5 days
    'normal': [[221, 30.3, -4.0, 11.2], [230, 33.5, -1.8, 20.3]],
    'cheap': [[80, 45.0, 3.1, 33.2], [87, 47.1, 3.3, 46.5]],
    's_dear': [[27226, 25.9, -6.7, 40.6], [8907, 26.7, -5.7, 45.2]],            # one stock, held 5 days
    's_cheap': [[7030, 39.6, 4.1, 75.3], [6028, 40.1, 3.3, 73.7]],
    's_all': [[97458, 30.2, -3.4, 50.2], [77074, 32.8, -1.6, 57.6]],
    'exp2': [[9995, 39.2, 9.0, 157.9], [4290, 41.0, 6.0, 152.9]],               # last 2 days of a series, held 1 day
    'far': [[66185, 33.5, -0.7, 14.5], [49778, 36.5, 0.2, 16.2]],               # two weeks or more left, 1 day
    'res': [[2145, 33.9, 1.0, 74.7], [1709, 32.7, -1.2, 71.5]],                 # held over a result
    'res_hi': [[718, 29.1, -3.8, 50.5], [613, 31.0, -3.9, 45.7]],               # price far above old result moves
    'res_ok': [[651, 37.0, 3.9, 84.8], [752, 36.4, 1.9, 86.5]],
}


def mood_of(q):
    return 'dear' if q >= FULL else 'normal' if q >= WEAK else 'cheap'


def result_moves(rows, dates):
    """[|move| %] from the close before each result day to the close after it (oldest first)"""
    days, out = [r[0] for r in rows], []
    for d in dates:
        i = bisect.bisect_left(days, d.isoformat())
        if 0 < i < len(rows) - 1 and rows[i - 1][4]:
            m = abs(rows[i + 1][4] / rows[i - 1][4] - 1) * 100
            if m < 30:
                out.append(m)
    return out


def fresh_next(raw, day):
    """next-month IV of this day"""
    p = [v for t, v in raw.get('nx') or [] if t[:10] == day and v]
    return p[-1] if p else None


def build(now):
    today = now.date()
    im = load_json(os.path.join(DATA, 'ivmove.json'))
    iv, px = load_iv(), load_px()
    tdays, results = trading_days(px, iv, today), load_results(today)
    asof = im['asof']
    day = dt.date.fromisoformat(asof)
    exp = next_expiry(day, tdays)
    roll = (exp - day).days <= MIN_LEFT
    left = sum(1 for d in tdays if today < d <= exp)

    rows = []
    for m in im['rows']:
        if m['sec'] == 'INDX' or m['why'] or m['d'] != asof or not m['a20']:
            continue
        v = fresh_next(iv[m['s']]['raw'], asof) if roll else m['iv']
        if v and (m['resd'] is None or m['resd'] > NEAR):
            rows.append({'s': m['s'], 'iv': v, 'est': r2(v * RANGE), 'mv': m['a20'], 'r': v * RANGE / m['a20']})
    q = st.median(r['r'] for r in rows) if len(rows) >= FEW else None
    rows.sort(key=lambda r: r['r'])
    out = [dict(r, r=r2(r['r'])) for r in rows]

    news = {}
    path = os.path.join(DATA, 'news.json')
    if os.path.exists(path):
        news = load_json(path)
    bad = {}
    for m in im['rows']:
        if m['why'] and m['why'] != 'ban':
            bad.setdefault(m['why'], []).append(m['s'])

    res = []
    for m in im['rows']:
        if m['sec'] == 'INDX' or m['resd'] is None or m['resd'] > SHOW:
            continue
        raw = iv[m['s']]['raw']
        mv = result_moves(px[m['s']], [d for d, _ in results.get(m['s'], []) if d < today])[-8:]
        # the live straddle is of the current month: it prices the result only when that comes before expiry
        s = raw.get('st') or []
        inside = dt.date.fromisoformat(m['res']) < exp and s and s[-1][0][:10] == asof and not m['why'] and m['px']
        pr = 100 * s[-1][1] / m['px'] if inside else None
        avg = st.mean(mv) if len(mv) >= 4 else None
        res.append({'s': m['s'], 'd': m['res'], 'n': m['resd'], 'x': m['resx'], 'pr': r2(pr), 'avg': r2(avg),
                    'max': r2(max(mv)) if avg else None, 'c': len(mv), 'k': r2(avg / pr) if avg and pr else None})
    res.sort(key=lambda r: (r['d'], r['s']))
    return {'t': now.strftime('%Y-%m-%d %H:%M'), 'asof': asof, 'q': r2(q), 'mood': mood_of(q) if q else None, 'n': len(rows),
            'nx': roll, 'exp': exp.isoformat(), 'left': left, 'last': left <= LAST, 'dear': [r for r in out[::-1] if r['r'] >= DEAR],
            'cheap': [r for r in out if ODD <= r['r'] <= CHEAP], 'bad': bad, 'res': res,
            'ev': [e for e in news.get('events') or [] if e['imp'] >= 3 and today.isoformat() <= e['date'] <= max(
                [d.isoformat() for d in tdays if d > today][:2] or [''])],
            'over': OVER, 'full': FULL, 'weak': WEAK, 'near': NEAR, 'stats': STATS}


def save(d):
    from paper_calls import storage
    b = storage()
    if not b:
        dump(FILE, d)
        return
    b.upload(FILE, json.dumps(d, separators=(',', ':')).encode(),
             {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    # until 23-12-2026 the file was in the bucket every member can read: take that copy away, here and in the Actions cache
    old = os.path.join(DATA, FILE)
    if os.path.exists(old):
        os.remove(old)
    pub = store.client()
    if any(f['name'] == FILE for f in store.retry(lambda: pub.list('', {'limit': 1000, 'search': FILE}))):
        store.rm([FILE])


def main():
    d = build(dt.datetime.now(IST))
    save(d)
    print('plan: mood %s (%s) from %d stocks, dear %d, cheap %d, results %d' % (
        d['mood'], d['q'], d['n'], len(d['dear']), len(d['cheap']), len(d['res'])))


if __name__ == '__main__':
    main()
