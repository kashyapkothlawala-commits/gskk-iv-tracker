"""Date cycles and W.D. Gann days of one stock, from its daily candles (numpy).

Used by strategy_calls.py (today) and tools/backtest_real_prices.py (every past day, each with older candles only).
An "event" day = the true range is 1.75x its 20-day average, or the open is a gap of 1 %+ and half that average.
Everything is about the NEXT trading day, so that a straddle can be bought, or a short option closed, the day before.
  cycle  the stock had clearly more events than usual (z = standard errors) in the past
           z1 / z3  on this day of the month / within a day of it, last 5 years
           zl       this many trading days before the monthly expiry, last 5 years
           zy       within a trading day of this date in earlier years (up to 12)
  gann   calendar days since the big tops and bottoms: 90, 180, 270, 360 ... (g90), all usual counts (gall),
           two or more counts together from smaller tops and bottoms (clu)
"""
import datetime as dt

import numpy as np

from build_analytics import true_range

YEARS5 = 1240
MAIN = [90, 180, 270, 360, 450, 540, 630, 720]
COUNTS = [30, 45, 60, 72, 90, 120, 135, 144, 180, 225, 240, 270, 288, 315, 360]


def rolling(x, n):
    """mean of the last n values up to each one"""
    c = np.cumsum(np.insert(np.nan_to_num(x), 0, 0))
    out = np.full(len(x), np.nan)
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def zscore(k, n, p):
    return (k - n * p) / np.sqrt(np.maximum(n * p * (1 - p), 1e-9))


def repeat(ev, key, want, width):
    """(z, share of days with an event, days) of the last 5 years on days whose key is within `width` of want[j]"""
    n = len(ev)
    z, rate, cnt = np.zeros(n), np.zeros(n), np.zeros(n)
    pad = lambda x: np.concatenate([[0], np.cumsum(x)])
    lo, hi = np.maximum(np.arange(n) + 1 - YEARS5, 0), np.arange(n) + 1
    base = (pad(ev)[hi] - pad(ev)[lo]) / (hi - lo)
    for v in np.unique(want):
        m = np.abs(key - v) <= width
        a, b, at = pad(m), pad(m * ev), want == v
        nn, kk = (a[hi] - a[lo])[at], (b[hi] - b[lo])[at]
        z[at], rate[at], cnt[at] = zscore(kk, nn, base[at]), kk / np.maximum(nn, 1), nn
    return z, rate, cnt


def yearly(ev, ords, target):
    """(z, share of years, years) with an event within a trading day of the same date, up to 12 years back"""
    n = len(ev)
    near = np.convolve(ev, [1, 1, 1], 'same') > 0
    k, c = np.zeros(n), np.zeros(n)
    dates = [dt.date.fromordinal(int(o)) for o in target]
    for y in range(1, 13):
        old = np.array([(d.replace(year=d.year - y) if (d.month, d.day) != (2, 29) else dt.date(d.year - y, 2, 28)).toordinal() for d in dates])
        i = np.searchsorted(ords, old)
        ok = (old > ords[1]) & (i < n)
        k += ok & near[np.minimum(i, n - 1)]
        c += ok
    base = np.roll(np.cumsum(near) / np.arange(1, n + 1), 2)
    return zscore(k, np.maximum(c, 1), base), k / np.maximum(c, 1), c, base


def pivots(hi, lo, w):
    """[(candle, candle where it is known)] highest high / lowest low of w candles on both sides"""
    return [(i, i + w) for i in range(w, len(hi) - w)
            if hi[i] == hi[i - w:i + w + 1].max() or lo[i] == lo[i - w:i + w + 1].min()]


def counts(ords, target, piv, days):
    """how many of the day counts from earlier tops / bottoms fall on the next trading day"""
    out = np.zeros(len(ords))
    for i, known in piv:
        out[known:] += np.isin(target[known:] - ords[i], days)
    return out


def study(rows, left, left_next, target):
    """arrays, one value per candle. rows = [date, o, h, l, c, ...], left / left_next = trading days to the expiry on
    this / the next trading day, target = the next trading day (ordinal)"""
    n = len(rows)
    o, h, l, c = (np.array([r[k] or r[4] for r in rows], float) for k in (1, 2, 3, 4))
    ords = np.array([dt.date.fromisoformat(r[0]).toordinal() for r in rows])
    tr = np.array([true_range(h[i], l[i], c[i], c[i - 1] if i else None) or 0 for i in range(n)])
    usual = np.roll(rolling(tr, 20), 1)
    gap = np.append(0, 100 * (o[1:] / c[:-1] - 1))
    ev = ((tr >= 1.75 * usual) | (np.abs(gap) >= np.maximum(1, 0.5 * usual))).astype(float)
    ev[np.abs(gap) > 30] = 0        # split / bonus
    dom, want = (np.array([dt.date.fromordinal(int(x)).day for x in a]) for a in (ords, target))
    out = {'ev': ev, 'tr': tr, 'usual': usual, 'base': np.array([ev[max(0, i + 1 - YEARS5):i + 1].mean() for i in range(n)])}
    for k, (key, w, width) in {'1': (dom, want, 0), '3': (dom, want, 1), 'l': (left, left_next, 0)}.items():
        out['z' + k], out['p' + k], out['n' + k] = repeat(ev, key, w, width)
    out['zy'], out['py'], out['ny'], out['basey'] = yearly(ev, ords, target)
    out['zmax'] = np.maximum.reduce([out[k] for k in ('z1', 'z3', 'zl', 'zy')])
    out['z2n'] = sum((out[k] >= 2).astype(int) for k in ('z1', 'zl', 'zy'))
    big, small = pivots(h, l, 60), pivots(h, l, 20)
    out['g90'], out['gall'], out['clu'] = counts(ords, target, big, MAIN), counts(ords, target, big, COUNTS), counts(ords, target, small, COUNTS)
    due = (out['g90'] > 0) | (out['gall'] > 0) | (out['clu'] >= 2)
    prevhi, prevlo = np.roll(h, 1), np.roll(l, 1)
    out['gann'] = due                                                   # a Gann day is the next trading day
    out['on'] = np.roll(due, 1) | np.roll(due, 2)                       # today or the last trading day was one
    out['conf'] = ((c > prevhi) | (c < prevlo)) & (tr >= usual)         # closed outside yesterday's range on a wide day
    return out


def gann_next(rows, day):
    """does a Gann count fall on `day` (the next trading day), or on a holiday / weekend just before it? The W.D. Gann
    page moves those dates the same way. Only for the list on the pages: 'on' keeps the exact dates of the backtest"""
    h, l = (np.array([r[k] or r[4] for r in rows], float) for k in (2, 3))
    ords = np.array([dt.date.fromisoformat(r[0]).toordinal() for r in rows])
    big, small = ([ords[i] for i, _ in pivots(h, l, w)] for w in (60, 20))
    return any(any(d - p in MAIN + COUNTS for p in big) or sum(d - p in COUNTS for p in small) >= 2
               for d in range(ords[-1] + 1, day.toordinal() + 1))


NAMES = {'1': 'd', '3': 'w', 'l': 'e', 'y': 'y'}      # day of the month, within a day of it, days to expiry, date of the year


def today(rows, tdays):
    """study() of the last candle: {'z', 'cyc': [kind, share %, cases, usual %], 'gann', 'on', 'conf', 'a20'}.
    tdays = trading days (dates) of the past and the next weeks"""
    from build_analytics import next_expiry
    pos = {d: i for i, d in enumerate(tdays)}

    def left(d):
        e = next_expiry(d, tdays)
        return pos[e] - pos[d] if d in pos and e in pos else 99
    days = [dt.date.fromisoformat(r[0]) for r in rows]
    nxt = days[1:] + [next(d for d in tdays if d > days[-1])]
    lefts = [left(d) for d in days]
    st = study(rows, np.array(lefts), np.array(lefts[1:] + [left(nxt[-1])]), np.array([d.toordinal() for d in nxt]))
    v = lambda k: float(st[k][-1])
    k = max(NAMES, key=lambda k: v('z' + k))
    return {'z': round(v('z' + k), 1), 'cyc': [NAMES[k], round(100 * v('p' + k)), int(v('n' + k)), round(100 * v('basey' if k == 'y' else 'base'))],
            'gann': gann_next(rows, nxt[-1]), 'on': bool(st['on'][-1]), 'conf': bool(st['conf'][-1]), 'a20': float(st['tr'][-20:].mean())}
