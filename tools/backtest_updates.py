"""Test of buying options before a business update (collector/business_updates.py) on NSE's real option closes, 2018 till now.

  pip install numpy pandas requests
  python tools/backtest_updates.py <folder for the downloads> <folder with the yearly history files 2018.csv.gz ...>
  (the history files are history_raw/ of the private bucket, made by collector/build_history.py; about 30 minutes the first time)

The day of an update is not known ahead, so the test only uses what was known: the days of the last six quarters. ATM call + put
of the nearest expiry are bought at the close before the earliest of these days and sold at the close of the day that knew the
update, or at the latest of the six days when nothing came. An update before the first day = no trade (missed).
Costs as in paper_calls.py (1.5 % of the premium + 0.01 % of the price, each way). An option that did not trade on the last day
gets its value from the other one. "same" = other stocks, without such updates, on the same days.
Prints STATS for build_updates.py and BACKTEST['UPD'] for strategy_calls.py. The kinds were compared on these same years, and
a few big winners make most of the profit, so the future can be weaker. Past results, not a guarantee.
"""
import datetime as dt
import functools
import glob
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

OUT, HIST = sys.argv[1], sys.argv[2]
sys.argv = [sys.argv[0], OUT, '2018']                 # backtest_real_prices.py reads its settings from here
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'tools')]
import backtest_real_prices as R  # noqa: E402
import business_updates as U  # noqa: E402
import paper_calls as P  # noqa: E402
from build_history import join_names, renames  # noqa: E402

FIRST, SPLIT, MINVOL = '2018-01', '2023', 20
GROUP = {'sales': 'sales', 'bank': 'bank', 'auto': 'auto'}       # all other kinds: rest


def history():
    """{(day, symbol of today): (symbol of that day, open, close)}, trading days"""
    h = pd.concat([pd.read_csv(p, usecols=['d', 's', 'isin', 'o', 'c', 'pc'], keep_default_na=False) for p in sorted(glob.glob(os.path.join(HIST, '20*.csv.gz')))
                   if os.path.basename(p) >= '2015'], ignore_index=True)
    new = join_names(h[['d', 's', 'isin']].to_dict('records'), renames())
    num = lambda c: pd.to_numeric(h[c], errors='coerce')
    px = {(d, new.get(s, s)): (s, o, c, pc) for d, s, o, c, pc in zip(h.d, h.s, num('o'), num('c'), num('pc'))}
    return px, sorted(set(h.d))


PX, DAYS = {}, []


@functools.lru_cache(None)
def options(d):
    """{symbol: {(C/P, strike): (close, contracts)}} of the nearest expiry, and the expiry"""
    p = os.path.join(OUT, 'fo', d + '.pkl')
    if not os.path.exists(p):
        return None, {}
    x = pd.read_pickle(p)
    e, out = x.e.min(), {}
    x = x[x.e == e]
    for s, cp, k, c, v in zip(x.s, x.cp, x.k, x.c, x.v):
        out.setdefault(s, {})[cp, k] = (c, v)
    return e, out


def trade(s, i, j):
    """bought at the close of DAYS[i], sold at the close of DAYS[j]: % of the premium after costs, or None"""
    a, b = PX.get((DAYS[i], s)), PX.get((DAYS[j], s))
    e, o = options(DAYS[i])
    o = o.get(a[0]) if a else None
    if not b or not o or DAYS[j] > e:
        return None
    for d in range(i + 1, j + 1):                                 # split, bonus or demerger on the way
        x, y = PX.get((DAYS[d], s)), PX.get((DAYS[d - 1], s))
        if not x or not y or not 0.75 < x[1] / y[2] < 1.3 or abs(x[3] / y[2] - 1) > 0.005:
            return None
    sp = a[2]
    both = [k for cp, k in o if cp == 'C' and ('P', k) in o]
    if not both:
        return None
    k = min(both, key=lambda k: abs(k - sp))
    c, p = o['C', k], o['P', k]
    paid = c[0] + p[0]
    if abs(k / sp - 1) > 0.025 or min(c[1], p[1]) < MINVOL or paid < max(abs(sp - k), 0.002 * sp):
        return None
    z = options(DAYS[j])[1].get(b[0], {})
    c, p = z.get(('C', k), (0, 0))[0], z.get(('P', k), (0, 0))[0]
    if not c and not p:
        return None
    c, p = c or max(0, p + b[2] - k), p or max(0, c + k - b[2])
    got = max(c + p, abs(b[2] - k))
    return 100 * (got - paid - P.cost([paid], sp) - P.cost([got], b[2])) / paid


def plan():
    """every trade the rule would have made: (symbol, group, entry, exit) and the number of missed updates"""
    out, missed = [], {}
    for (s, k), v in U.load().items():
        g = GROUP.get(k, 'rest')
        v = v if k == 'auto' else [t for t in v if t.month in U.QUARTER]
        for d in pd.period_range(FIRST, DAYS[-1][:7], freq='M').astype(str):
            if k != 'auto' and int(d[5:]) not in U.QUARTER:
                continue
            old = [t for t in v if t.strftime('%Y-%m') < d]
            e = U.expect(old, d, DAYS) if old else None
            if not e or not U.active(old, dt.date.fromisoformat(e['eve']), k == 'auto'):
                continue
            i, j = DAYS.index(e['eve']), DAYS.index(e['last'])
            now = [U.reaction(t, DAYS) for t in v if t.strftime('%Y-%m') == d]
            if now and now[0] <= i:
                missed[g] = missed.get(g, 0) + 1
                continue
            out.append((s, g, i, min([j] + now)))
    return out, missed


def line(v):
    v = sorted(v)
    return [len(v), round(100 * sum(x > 0 for x in v) / len(v)), round(sum(v) / len(v), 1), round(v[len(v) // 2], 1)] if v else [0, 0, 0, 0]


def main():
    global PX, DAYS
    PX, DAYS = history()
    todo, missed = plan()
    need = sorted({DAYS[x] for t in todo for x in t[2:]})
    os.makedirs(os.path.join(OUT, 'fo'), exist_ok=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(R.download, [(dt.date.fromisoformat(d), 'fo') for d in need if not os.path.exists(os.path.join(OUT, 'fo', d + '.pkl'))]))
    pub, rnd, got = {s for s, _ in U.load()}, random.Random(1), []
    rest = sorted({s for d, s in PX if d == DAYS[-1]} - pub)
    for s, g, i, j in todo:
        r = trade(s, i, j)
        if r is None:
            continue
        got.append((g, DAYS[i], s, r))
        if g == 'sales':
            got += [('same', DAYS[i], o, x) for o in rnd.sample(rest, 12) for x in [trade(o, i, j)] if x is not None]
    print('missed (published before the first expected day):', missed)
    print('STATS =', {g: [line([r for a, d, _, r in got if a == g and (d < SPLIT) == early]) for early in (True, False)] for g in ('sales', 'same', 'bank', 'rest', 'auto')})
    sale = [(d, s, r) for g, d, s, r in got if g == 'sales']
    print("'UPD':", [dict(n=len(v), win=round(100 * sum(r > 0 for r in v) / len(v), 1), avg=round(sum(v) / len(v), 1), worst=round(min(v)))
                     for a, b in (('2022', '2025'), ('2025', '9'), ('2018', '2022')) for v in [[r for d, _, r in sale if a <= d < b]] if v])
    top = sorted((r for _, _, r in sale), reverse=True)
    print('sales without the best 5 and 10: %.1f %.1f' % (sum(top[5:]) / len(top[5:]), sum(top[10:]) / len(top[10:])))
    by = {}
    for _, s, r in sale:
        by.setdefault(s, []).append(r)
    for s, v in sorted(by.items(), key=lambda x: -sum(x[1]) / len(x[1])):
        print('%-11s' % s, line(v))


if __name__ == '__main__':
    main()
