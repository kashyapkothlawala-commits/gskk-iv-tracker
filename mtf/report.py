"""tables and mtf_backtest.json from the sums of backtest.py"""
import json

import numpy as np

import engine as E
from backtest import BINS, KINDS, MONTHS, SIDE, ST, Y0, edge, rate  # noqa: F401

METHOD = [('Traditional', 'Trad'), ('CPR', 'CPR'), ('Camarilla', 'Cam'), ('Fibonacci', 'Fib'), ('Woodie', 'Woodie'), ('DeMark', 'DeMark'),
          ('Previous High / Low', ('Prev High', 'Prev Low')), ('Previous Close', 'Prev Close'), ('ATR', 'ATR'), ('Volume Profile', ('POC', 'VAH', 'VAL')),
          ('VWAP', 'VWAP'), ('Swing High / Low', 'Swing')]
IDX = [[i for i, n in enumerate(E.NAMES) if n.startswith(p)] for _, p in METHOD]
HOLD = (2026 - Y0) * 12 + 6                # July 2026 and later: looked at once, at the end
TRAIN, TEST = 24, 6


def line(x, y=None):
    """x real, y comparison [month, stats] -> dict for the page"""
    d, t, n = edge(x, y)
    s, f = x.sum(0), y.sum(0)
    q = lambda a, i: round(float(a[i] / max(a[0], 1)), 3)
    return {'n': n, 'turn': r1(rate(x)), 'base': r1(rate(y)), 'edge': r1(d), 't': r1(t), 'brk': r1(100 * s[2] / max(s[0], 1)),
            'false': r1(100 * s[3] / max(s[2], 1)), 'false_base': r1(100 * f[3] / max(f[2], 1)), 'net': q(s, 5), 'net_base': q(f, 5),
            'gain': q(s, 4), 'mfe': q(s, 6), 'mae': q(s, 7)}


def r1(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 1)


def walk(cells):
    """cells: {key: (real, near)} -> methods chosen on 24 months, sums of the next 6 months for the chosen ones"""
    first = min(np.flatnonzero(x[:, 0])[0] for x, _ in cells.values() if x[:, 0].any())
    got, base, picks, steps = np.zeros((MONTHS, len(ST))), np.zeros((MONTHS, len(ST))), {}, 0
    a = first + TRAIN
    while a < HOLD:
        b, steps = min(a + TEST, HOLD), steps + 1
        for k, (x, y) in cells.items():
            d, t, n = edge(x[a - TRAIN:a], y[a - TRAIN:a])
            if n >= 200 and d > 0 and t > 2:
                picks[k] = picks.get(k, 0) + 1
                got[a:b] += x[a:b]
                base[a:b] += y[a:b]
        a = b
    return got, base, picks, steps


def build(path):
    z = np.load(path)
    lev, per, out = z['lev'].astype('f8'), z['per'].astype('f8'), {'tf': {}, 'method': {}, 'zone': {}}
    both = lev.sum(3)                                                       # tf, name, kind, month, stat
    cells = {}
    for t, tf in enumerate(E.TF):
        core = both[t][E.COUNTED].sum(0)
        out['tf'][tf] = {'all': line(core[0], core[1]), 'mix': r1(edge(core[0], core[2])[0]),
                         'side': {s: line(*lev[t][E.COUNTED].sum(0)[:2, g]) for g, s in enumerate(SIDE)},
                         'hold': line(core[0][HOLD:], core[1][HOLD:])}
        out['method'][tf] = {}
        for (name, _), ix in zip(METHOD, IDX):
            m = both[t][ix].sum(0)
            cells[tf + ' ' + name] = (m[0], m[1])
            out['method'][tf][name] = line(m[0][:HOLD], m[1][:HOLD]) | {'mix': r1(edge(m[0][:HOLD], m[2][:HOLD])[0])}
    for k in BINS:
        y = z['z_' + k]
        out['zone'][k] = [line(y[g, 0], y[g, 1]) | {'from': b} for g, b in enumerate(BINS[k])]
    g, b, picks, steps = walk({k: v for k, v in cells.items() if v[0][:, 0].any()})
    out['walk'] = {'out': line(g, b) if g.any() else None, 'picks': dict(sorted(picks.items(), key=lambda v: -v[1])), 'steps': steps}
    best = [k for k, n in picks.items() if n >= steps / 2]
    h = [sum(cells[k][i][HOLD:] for k in best) for i in (0, 1)] if best else None
    out['hold'] = {'methods': best, 'out': line(*h)} if best else {'methods': []}
    # is any stock better than chance allows? t values of the stocks should spread with about 1 when all are alike
    ts = []
    for s in range(len(per)):
        x = per[s][:, E.COUNTED].sum((0, 1))
        a, b = x[:2, 1] + x[:2, 2] + 1e-9
        p, q = x[0, 1] / a, x[1, 1] / b
        ts.append((p - q) / np.sqrt(max(p * (1 - p) / a + q * (1 - q) / b, 1e-12)))
    out['stocks'] = {'n': len(ts), 'spread': round(float(np.std(ts)), 2), 'mean_t': round(float(np.mean(ts)), 2)}
    m = np.flatnonzero(both[0, :, 0, :, 0].sum(0))
    mon = lambda i: '%d-%02d' % (Y0 + i // 12, i % 12 + 1)
    out['span'] = [mon(m[0]), mon(m[-1])] if len(m) else None
    return out


def show(path):
    o = build(path)
    with open(path.replace('.npz', '.json'), 'w') as f:
        json.dump(o, f, separators=(',', ':'))
    f = lambda d: 'n %9d turn %5s near %5s edge %5s t %5s | false %5s / %5s | net %% %6.3f / %6.3f | mae %.2f' % (
        d['n'], d['turn'], d['base'], d['edge'], d['t'], d['false'], d['false_base'], d['net'], d['net_base'], d['mae'])
    print('5-minute data', o['span'])
    for tf, d in o['tf'].items():
        print('\n%-3s all      ' % tf, f(d['all']), '| mix', d['mix'])
        for s, x in d['side'].items():
            print('    %-9s' % s, f(x))
        print('    Jul-Dec 26', f(d['hold']))
        for n, x in o['method'][tf].items():
            print('      %-20s' % n, f(x), '| mix', x['mix'])
    for k, v in o['zone'].items():
        print('\nzones by', k)
        for x in v:
            print('   from %3d' % x['from'], f(x))
    print('\nwalk-forward', o['walk'])
    print('hold-out', o['hold'])
    print('stocks', o['stocks'])


def publish(path):
    """the result with the words of mtf/verdict.json -> private bucket, read by the page"""
    import os
    import data  # noqa: F401  (collector on the path)
    from paper_calls import storage
    with open(path) as f:
        o = json.load(f)
    v = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verdict.json')
    if not os.path.exists(v):
        print('no verdict.json yet: the page keeps saying that the test is running')
        return
    with open(v) as f:
        o |= json.load(f)
    storage().upload('mtf_backtest.json', json.dumps(o, separators=(',', ':')).encode(),
                     {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})


if __name__ == '__main__':
    import sys
    publish(sys.argv[2])
