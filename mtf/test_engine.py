"""python mtf/test_engine.py : candle times, formulas and the "levels never change" test, on made-up prices"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bars  # noqa: E402
import engine as E  # noqa: E402


def world(n=260, seed=3):
    import datetime as dt
    r, d, days = np.random.default_rng(seed), dt.date(2025, 10, 1), []
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += dt.timedelta(days=1)
    p, x, rows = 1000.0, np.empty((n, 75, 5)), []
    for i, d in enumerate(days):
        s = p * np.exp(np.cumsum(r.normal(0, .0012, 76)))
        o, c = s[:-1], s[1:]
        h, l = np.maximum(o, c) * (1 + r.uniform(0, 4e-4, 75)), np.minimum(o, c) * (1 - r.uniform(0, 4e-4, 75))
        x[i] = np.round(np.c_[o, h, l, c, r.integers(100, 9999, 75)] * [100, 100, 100, 100, 1])
        last = x[i, 74, 3] / 100
        rows.append((d.isoformat(), x[i, 0, 0] / 100, x[i, :, 1].max() / 100, x[i, :, 2].min() / 100, last, x[i, :, 4].sum()))
        p = last
    return np.array([int(d.strftime('%Y%m%d')) for d in days], 'i4'), x.astype('i8'), rows


def everything(days, x, rows, cut=None):
    """levels of all timeframes; cut = only the first `cut` base candles (and the days that are over by then)"""
    b = E.intraday(days, x, rows)
    nd = len(rows)
    if cut is not None:
        nd = int(b.di[cut - 1]) + 1 if cut == len(b.c) or b.di[cut] != b.di[cut - 1] else int(b.di[cut - 1])
        for k in ('o', 'h', 'l', 'c', 'v', 'slot', 'di'):
            setattr(b, k, getattr(b, k)[:cut])
    bd, out = E.day_base(rows[:nd]), {}
    vw, st = E.anchors(b, bd), E.starts(b)
    for tf in E.TF:
        c = E.candles(b, tf) if tf in E.MINUTES else E.higher(bd, tf)
        if tf in E.MINUTES and cut is not None and cut < len(everything.b.c) and everything.b.di[cut] == b.di[-1]:
            m = E.MINUTES[tf] // 5                        # the running candle is not complete
            if everything.b.slot[cut] // m == b.slot[-1] // m and len(c.c) and c.end[-1] == cut:
                c = E.NS(tf=tf, **{k: getattr(c, k)[:-1] for k in ('o', 'h', 'l', 'c', 'v', 'end', 'di', 'k')})
        out[tf] = E.levels(c, b if tf in E.MINUTES else bd, vw[tf], st if tf in E.MINUTES else None)
    return out


def main():
    days, x, rows = world()
    d2, x2 = bars.unpack(bars.pack(days, x))
    assert (d2 == days).all() and (x2 == x).all()
    b = everything.b = E.intraday(days, x, rows)
    for tf, n0, n1 in (('1H', 6, 6), ('75m', 5, 5), ('4H', 2, 2)):
        c = E.candles(b, tf)
        cnt = np.bincount(c.di)
        old = days < E.CAS
        assert (cnt[old] == n0).all() and (cnt[~old] == n1).all(), (tf, cnt)
    c = E.candles(b, '75m')
    i = 7
    assert abs(c.h[5 * i + 1] - x[i, 15:30, 1].max() / 100) < 1e-9 and abs(c.c[5 * i + 4] - x[i, 74, 3] / 100) < 1e-9
    j = int(np.flatnonzero(days >= E.CAS)[2])               # after 3 August 2026 the 75m candle ends with the official close
    assert abs(c.c[5 * j + 4] - rows[j][4]) < 1e-9 and c.v[5 * j + 4] == x[j, 60:72, 4].sum()
    assert len(E.candles(b, '1H', short=0).c) == 6 * len(days) + (days < E.CAS).sum()
    # formulas: O 100, H 110, L 95, C 105
    one = E.NS(tf='D', o=np.full(20, 100.), h=np.full(20, 110.), l=np.full(20, 95.), c=np.full(20, 105.), v=np.ones(20), end=np.arange(1, 21), di=np.arange(20))
    lv = dict(zip(E.NAMES, E.levels(one, one, np.full(20, 1.)).M[19]))
    P = 310 / 3
    want = {'Trad R1': 2 * P - 95, 'Trad S3': 95 - 2 * (110 - P), 'CPR TC': 2 * P - 102.5, 'CPR BC': 102.5, 'Cam R3': 105 + 15 * 1.1 / 4,
            'Fib S2': P - .618 * 15, 'Woodie P': 103.75, 'DeMark R1': (220 + 95 + 105) / 2 - 95, 'Prev Close': 105, 'ATR +1': 120}
    for k, v in want.items():
        assert abs(lv[k] - v) < 1e-9, (k, lv[k], v)
    # volume profile against the slow way
    r = np.random.default_rng(0)
    l = r.uniform(90, 110, 300)
    h, v = l + r.uniform(.01, 3, 300), r.uniform(1, 9, 300)
    e = np.linspace(l.min(), h.max(), E.BINS + 1)
    w = (np.clip(np.minimum(h[:, None], e[1:]) - np.maximum(l[:, None], e[:-1]), 0, None) / (h - l)[:, None] * v[:, None]).sum(0)
    assert abs(E.profile(h, l, v)[0] - (e[w.argmax()] + e[w.argmax() + 1]) / 2) < 1e-6
    # levels never change: cut the data anywhere, the older levels stay exactly the same
    full = everything(days, x, rows)
    for cut in (75 * 120 + 8, 75 * 200, len(b.c) - 72 * 5 + 31, len(b.c) - 1):
        part = everything(days, x, rows, cut)
        for tf in E.TF:
            n = len(part[tf].c)
            assert n and np.array_equal(part[tf].M, full[tf].M[:n], equal_nan=True) and (part[tf].trend == full[tf].trend[:n]).all(), (tf, cut)
    print('all tests passed')


if __name__ == '__main__':
    main()
