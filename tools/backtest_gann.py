"""Do the levels of the W.D. Gann page (collector/build_gann.py) hold price better than levels at random places?

  python tools/backtest_gann.py px.pkl     px.pkl = {script: (dates, array of o, h, l, c)}, adjusted daily prices

Every 5th day the zones are worked out with older candles only. The first touch in the next 5 days counts: did price then
close a usual day away on the side it came from (held), or a usual day beyond the zone (broke), within 10 days?
The same zones moved by 0.75 to 3 usual days, up or down at random, are the yardstick.
Second table: the 10-day move after a close above / below the 1x1 line of the newest big top or bottom.
"""
import os, sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import build_gann as G  # noqa: E402

GAP, HOLD, RANDOM = 5, 10, 8
PX = None


def one(s):
    d, a = PX[s]
    x = G.Script([[d[i], *a[i]] for i in range(len(d))])
    rng = np.random.default_rng(sum(map(ord, s)))
    out, side = [], []
    for i in range(150, len(d) - GAP - HOLD, GAP):
        z = x.zones(i)
        u, c0 = x.a[i], x.c[i]
        v, n = np.array([p for p, _, _ in z]), np.array([k for _, k, _ in z])
        one_way = {m: np.array([m in {g[1] for g in gs} for _, _, gs in z], bool) for m in 'SRAO'}
        for r in range(RANDOM + 1):
            L = v + (rng.uniform(.75, 3, len(v)) * rng.choice([-1, 1], len(v)) * u if r else 0)
            for j, p in enumerate(L):
                sup = p < c0
                w = slice(i + 1, i + 1 + GAP)
                hit = x.l[w] <= p if sup else x.h[w] >= p
                if not hit.any():
                    continue
                t = i + 1 + int(hit.argmax())
                m = (x.c[t:t + HOLD] - p) / u * (1 if sup else -1)
                up, dn = m >= 1, m <= -1
                a1, b1 = (int(up.argmax()) if up.any() else 99), (int(dn.argmax()) if dn.any() else 99)
                if a1 != b1:
                    out.append((d[t][:7], r > 0, n[j], a1 < b1, *(one_way[k][j] for k in 'SRAO')))
        line = x.line(i)
        if line:
            side.append((d[i][:7], c0 > line[0], 100 * (x.c[i + HOLD] / c0 - 1)))
    return out, side


def load(p):
    global PX
    PX = pd.read_pickle(p)


def main():
    load(sys.argv[1])
    with Pool(4, load, (sys.argv[1],)) as p:
        res = p.map(one, sorted(PX), 4)
    x = pd.DataFrame([r for a, _ in res for r in a], columns=['m', 'rnd', 'n', 'held', *'SRAO'])
    y = pd.DataFrame([r for _, b in res for r in b], columns=['m', 'above', 'move'])
    per = [('2011-21', '2011', '2022'), ('2022-24', '2022', '2025'), ('2025-26', '2025', '2027')]
    sets = [('all', x.n > 0), ('1 method', x.n == 1), ('2 methods', x.n == 2), ('3+ methods', x.n >= 3)] + [
        (n, x[k]) for k, n in (('S', 'Square of 9'), ('R', 'range parts'), ('A', 'angles'), ('O', 'old top / bottom'))]
    for name, m in sets:
        line = '%-17s' % name
        for lab, a, b in per:
            g = x[m & (x.m >= a) & (x.m < b)]
            q = g.groupby(['m', 'rnd']).held.agg(['size', 'sum']).unstack('rnd').fillna(0).to_numpy()   # n real, n random, held real, held random
            f = lambda z: 100 * (z[:, 2].sum() / z[:, 0].sum() - z[:, 3].sum() / z[:, 1].sum())
            rg = np.random.default_rng(1)
            se = np.std([f(q[rg.integers(0, len(q), len(q))]) for _ in range(300)])
            line += ' | %s %6d touches, held %.1f%%, random %.1f%% (%+.1f, error %.1f)' % (
                lab, q[:, 0].sum(), 100 * q[:, 2].sum() / q[:, 0].sum(), 100 * q[:, 3].sum() / q[:, 1].sum(), f(q), se)
        print(line)
    y['move'] -= y.groupby('m').move.transform('mean')          # against all scripts of the same month
    for lab, a, b in per:
        g = y[(y.m >= a) & (y.m < b)]
        k = g.groupby(['m', 'above']).move.mean().unstack()
        df = (k[True] - k[False]).dropna()
        print('1x1 line', lab, '10-day move above minus below: %+.2f%% (error %.2f)' % (df.mean(), df.std() / len(df) ** .5))


if __name__ == '__main__':
    main()
