"""Test of the Next Month Decay page (collector/build_decay.py) on NSE's real option closes, 2012 till now.

  pip install numpy pandas requests
  python tools/backtest_decay.py <folder for the downloads> <folder with the yearly history files 2010.csv.gz ...>
  (the history files are history_raw/ of the private bucket, made by collector/build_history.py; about 40 minutes the first
  time, 1.5 GB; later 5 minutes)

For every stock and month: sell the next month at the close, 8 days before to 3 days after this month's expiry, buy back at the
close 5 trading days after expiry (or 5 days later for the "when" table). Same strikes, real closes; a strike that did not
trade that day gets its model price with that day's ATM IV. Costs as in paper_calls.py (1.5 % of the premium + 0.01 % of the
price, each way). Trades over a split, bonus or demerger are left out. F&O ban, news and deals are not in it.
One trade per stock and month: the first day it fits. Prints STATS for build_decay.py.
The limits were chosen on 2012-21 AND after a look at 2022-26, so real results can be lower. Past results, not a guarantee.
"""
import datetime as dt
import glob
import math
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

OUT, HIST = sys.argv[1], sys.argv[2]
sys.argv = [sys.argv[0], OUT, '2012']                 # backtest_real_prices.py reads its settings from here
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'tools')]
import backtest_real_prices as R  # noqa: E402
import build_decay as D  # noqa: E402
import paper_calls as P  # noqa: E402
from build_analytics import load_results  # noqa: E402
from build_history import ex_dates  # noqa: E402

SPLIT = 2022


def history():
    h = pd.concat([pd.read_csv(p) for p in sorted(glob.glob(os.path.join(HIST, '20*.csv.gz'))) if os.path.basename(p) >= '2010'], ignore_index=True)
    up = {}

    def find(a):
        while up.setdefault(a, a) != a:
            a = up[a]
        return a
    for s, i in h[['s', 'isin']].dropna().drop_duplicates().values:      # a renamed script keeps its ISIN
        up[find('S' + s)] = find('I' + i)
    last, new = h.groupby('s').d.max(), {}
    for s in last.index:
        r = find('S' + s)
        if r not in new or last[s] > last[new[r]]:
            new[r] = s
    names = {s: new[find('S' + s)] for s in last.index}
    h['n'] = h.s.map(names)
    return h, names


def feats(job):
    n, rows, ex, res = job
    return n, D.features(rows, ex, res)


def month(job):
    """all trades of one sold month. days = [(offset from this month's expiry, day)] up to its own expiry"""
    m, days, names, F, results = job
    q, day = defaultdict(dict), dict(days)
    end = days[-1][1]
    for o, d in days:
        x = pd.read_pickle(os.path.join(OUT, 'fo', d + '.pkl'))
        for s, g in x[x.e.str[:7] == m].groupby('s', sort=False):
            q[names.get(s, s)][o] = {(a, k): (c, v) for a, k, c, v in zip(g.cp, g.k, g.c, g.v)}
    late, out = day[days[-1][0] - D.WEEK + 1], []
    left = lambda o: (dt.date.fromisoformat(end) - dt.date.fromisoformat(day[o])).days / 365
    for s, by in q.items():
        fs, res = F.get(s, {}), results.get(s, [])
        for o in range(D.FIRST, 13):
            f, x = o in by and fs.get(day.get(o)), o + 5 if o >= 0 else D.EXIT
            if not f or x not in day:
                continue
            iv, sp, opt = f['iv2'] if o <= 0 else f['iv1'], f['c'], by[o]
            both = [k for cp, k in opt if cp == 'C' and ('P', k) in opt]
            if not iv or not iv > 0 or not both or any(day[o] >= r and (dt.date.fromisoformat(day[o]) - dt.date.fromisoformat(r)).days < 2 for r in res):
                continue
            k = min(both, key=lambda k: abs(k - sp))
            c, p = opt['C', k], opt['P', k]
            if abs(k / sp - 1) > 0.025 or min(c[1], p[1]) < D.MINVOL or c[0] + p[0] < max(abs(sp - k), 0.002 * sp):
                continue
            path = [fs.get(day[z]) for z in range(o + 1, x + 1)]
            if None in path or any(abs(g['c'] / g['adj'] / (f['c'] / f['adj']) - 1) > 0.005 for g in path):
                continue
            g, q1, t1 = path[-1], by.get(x, {}), left(x)
            v1 = (g['iv2'] if x <= 0 else g['iv1']) or iv
            v1 = (v1 if v1 == v1 else iv) / 100

            def worth(cp, k):
                real, fair = max(0, g['c'] - k if cp == 'C' else k - g['c']), P.model(cp, g['c'], k, t1, v1)
                a = q1.get((cp, k), (0, 0))[0]
                return max(a if a > 0 and abs(a - fair) <= max(0.5 * fair, 0.01 * g['c']) else fair, real)

            def profit(legs):
                now = [worth(cp, k) for _, cp, k, _ in legs]
                return sum(l[0] * (w - l[3]) for l, w in zip(legs, now)) - P.cost([l[3] for l in legs], sp) - P.cost(now, g['c'])
            r = {'m': m, 's': s, 'o': o, 'rk': f.get('rank'), 'r': f.get('r'), 'mv': len(D.restless(f)), 'jump': f.get('jump'),
                 'kind': D.result_kind(res, day[o], end, late, day[x]), 'pre': 100 * (c[0] + p[0]) / sp,
                 'str': 100 * profit([(-1, 'C', k, c[0]), (-1, 'P', k, p[0])]) / (c[0] + p[0])}
            legs = D.condor(opt, sp, iv / 100, left(o))
            if legs:
                cr, w = D.credit(legs)
                r['con'] = 100 * (max(cr - w, min(cr, profit(legs)))) / (w - cr)
            out.append(r)
    return out


def table(x):
    """[[cases, won %, average %, 1 in 20 lost more than this %] for con, for str] of [before SPLIT, since]"""
    out = {}
    for nm in ('con', 'str'):
        out[nm] = []
        for y in (x[x.m < str(SPLIT)], x[x.m >= str(SPLIT)]):
            y = y[y[nm].notna()].sort_values('o').drop_duplicates(['m', 's'])
            out[nm].append([len(y), round(100 * float((y[nm] > 0).mean())), round(float(y[nm].mean()), 1), round(float(y[nm].quantile(0.05)))] if len(y) else None)
            if len(y):
                a = y.groupby('m')[nm].mean()
                print('     %s %d months, average of the months %+.1f, months with a profit %.0f%%' % (nm, len(a), a.mean(), 100 * (a > 0).mean()))
    return out


def main():
    os.makedirs(os.path.join(OUT, 'fo'), exist_ok=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(R.download, [(d, 'fo') for d in R.days_from(dt.date(2012, 1, 1))]))
    h, names = history()
    results = {s: [d.isoformat() for d, _ in v] for s, v in load_results(dt.date.today()).items()}
    exd = defaultdict(set)
    for s, d in R.BREAKS | {(s, d) for s, v in ex_dates().items() for d in v}:
        exd[names.get(s, s)].add(d)
    h = h.sort_values(['n', 'd']).drop_duplicates(['n', 'd'], keep='last')
    jobs = [(n, [[None if isinstance(v, float) and v != v else v for v in r] for r in g[['d', 'o', 'h', 'l', 'c', 'iv1', 'iv2']].values.tolist()],
             exd.get(n, ()), results.get(n, [])) for n, g in h.groupby('n')]
    with ProcessPoolExecutor() as ex:
        F = dict(ex.map(feats, jobs, chunksize=4))
    days = sorted(os.path.basename(p)[:10] for p in glob.glob(os.path.join(OUT, 'fo', '*.pkl')))
    pos = {d: i for i, d in enumerate(days)}
    near = h.groupby('d').e1.agg(lambda x: x.mode()[0][:7]).reset_index().groupby('e1').d.max().to_dict()   # month -> last trading day
    ms = [m for m in sorted(near) if near[m] in pos][:-1]                                    # the running month is not over
    todo = []
    for a, b in zip(ms, ms[1:]):
        i, j = pos[near[a]], pos[near[b]]
        if i + D.FIRST >= 0:
            sel = [(k - i, days[k]) for k in range(i + D.FIRST, j + 1)]
            want = {d for _, d in sel}
            todo.append((b, sel, names, {s: {d: v[d] for d in want if d in v} for s, v in F.items()}, results))
    with ProcessPoolExecutor() as ex:
        T = pd.DataFrame([r for x in ex.map(month, todo) for r in x])
    T['new'] = T.m >= str(SPLIT)
    print('sold on day .. from expiry, all stocks without a result before the end (con / str, average of the months)')
    y = T[T.kind != 'no'].groupby(['new', 'm', 'o'])[['con', 'str', 'pre']].mean().groupby(['new', 'o']).mean().round(1)
    print(y.unstack(0).to_string())
    ok, best, late = T.kind != 'no', T.o <= D.BEST, T.o.between(D.BEST + 1, D.LAST)
    fit = (T.rk >= D.RANK) & (T.r >= D.DEAR)
    calm = T.mv == 0
    sets = {'all': ok & best, 'A': ok & fit & calm & best, 'B': ok & fit & ~calm & best, 'A_none': fit & calm & best & (T.kind == ''),
            'A_week': fit & calm & best & (T.kind == 'week'), 'late': ok & fit & calm & late, 'after': ok & fit & calm & T.o.between(1, 3),
            'jump': ok & fit & best & (T.jump >= D.JUMP), 'nojump': ok & fit & best & (T.jump < D.JUMP), 'cheap': ok & best & ~fit}
    out = {}
    for k, x in sets.items():
        print(k)
        out[k] = table(T[x])
    print('STATS = {')
    for k, v in out.items():
        print("    '%s': %s," % (k, v))
    print('}')


if __name__ == '__main__':
    main()
