"""Do the dates of the F&O Cycle & Gann Dates page (docs/ganndates.html) mean anything? NSE stocks, older candles only.

  python tools/backtest_gann_dates.py px.pkl     px.pkl = {script: (adjusted [date, o, h, l, c] rows, build_timecycle.moves())}

1 Gann dates: a turn (highest / lowest of 5 or 10 days on both sides) within a day, or a big day (range 1.75x usual), more
  often than on all days of the same stock? Also by the number of counts that meet on the date.
2 Seasonal weeks: a week that closed in one direction in 70 / 80 / 90 %+ of the last 15 years (8+): the same again next year?
"""
import datetime as dt, os, sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import build_mcx as M  # noqa: E402

LEVELS = (0.7, 0.8, 0.9)


def gann_test(rows):
    """[(test, counts on the date, happened, usual share)]"""
    days = [r[0] for r in rows]
    n, pos = len(days), {d: i for i, d in enumerate(days)}
    h, l, c = (np.array([r[k] for r in rows], float) for k in (2, 3, 4))
    tn = M.turns(rows)
    due = np.zeros(n, int)
    start, end = dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1])
    known = {w: {days[i]: days[min(i + w, n - 1)] for i, _ in tn[w]} for w in tn}
    for d, v in M.gann(days, tn, start, end).items():
        v = [x for x in v if known[M.BIG if x[1] in 'TB' else M.SMALL][x[2]] < d]
        if not (any(x[1] in 'TB' for x in v) or len(v) >= 2):
            continue
        d = dt.date.fromisoformat(d)
        while d <= end and d.isoformat() not in pos:
            d += dt.timedelta(days=1)
        if d <= end:
            due[pos[d.isoformat()]] += len(v)
    use = np.zeros(n, bool)
    use[70:-12] = True
    out = []
    for w in (5, 10):
        t = np.zeros(n, bool)
        t[[i for i, _ in M.pivots(h, l, w)]] = True
        out.append(('turn%d' % w, t | np.roll(t, 1) | np.roll(t, -1)))
    tr = np.r_[0, np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])]
    big = np.zeros(n, bool)
    for i in range(22, n):
        big[i] = tr[i] >= 1.75 * tr[i - 20:i].mean()
    out.append(('big day', big))
    return [(k, int(due[i]), bool(t[i]), float(t[use].mean())) for k, t in out for i in np.flatnonzero(use & (due > 0))]


def week_test(mv):
    """[(year, share of the past years, happened again, usual share of that year)]"""
    P = np.cumprod(np.r_[1, [1 + m[1] / 100 for m in mv]])
    ords = np.array([dt.date.fromisoformat(m[0]).toordinal() for m in mv])
    first, last, out = int(mv[0][0][:4]), int(mv[-1][0][:4]), []
    for doy in range(0, 364, 7):
        d = dt.date(2023, 1, 1) + dt.timedelta(days=doy)
        v = {y: M.week(ords, P, d, y) for y in range(first, last + 1)}
        for y in range(first + 8, last + 1):
            old = [v[z] for z in range(y - M.YEARS, y) if v.get(z) is not None]
            up, dn = sum(x > 0 for x in old), sum(x < 0 for x in old)
            if v[y] is None or len(old) < 8 or max(up, dn) < M.SAME * len(old):
                continue
            i = np.searchsorted(ords, dt.date(y, 1, 1).toordinal())
            b = P[i + 5:i + 255]
            base = np.mean(b > P[i:i + 250][:len(b)])
            out.append((y, max(up, dn) / len(old), v[y] > 0 if up > dn else v[y] < 0, base if up > dn else 1 - base))
    return out


def one(x):
    rows, mv = x
    return gann_test(rows), week_test(mv)


def main():
    px = pd.read_pickle(sys.argv[1])
    with Pool() as p:
        res = p.map(one, [px[s] for s in sorted(px)], 4)
    g = pd.DataFrame([r for a, _ in res for r in a], columns=['test', 'n', 'hit', 'usual'])
    print('%d stocks, %d Gann dates' % (len(px), (g.test == 'turn5').sum()))
    for lab, m in (('all', g.n > 0), ('1 count', g.n == 1), ('2 counts', g.n == 2), ('3+ counts', g.n >= 3)):
        for t, x in g[m].groupby('test'):
            print('%-9s %-8s %6d dates %.1f%%, usual %.1f%%' % (lab, t, len(x), 100 * x.hit.mean(), 100 * x.usual.mean()))
    w = pd.DataFrame([r for _, b in res for r in b], columns=['y', 'share', 'hit', 'usual'])
    for s in LEVELS:
        x = w[w.share >= s - 1e-9]
        q = x.groupby('y').apply(lambda z: pd.Series({'d': (z.hit - z.usual).mean()}), include_groups=False).d
        print('weeks %d%%+: %d cases, again %.1f%%, any week %.1f%%; better in %d of %d years' % (
            100 * s, len(x), 100 * x.hit.mean(), 100 * x.usual.mean(), (q > 0).sum(), len(q)))


if __name__ == '__main__':
    main()
