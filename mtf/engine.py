"""GSKK MTF SMART PIVOT ENGINE: candles, levels, zones and scores. Pure numpy, no network, no files.

The page (mtf/build.py) and the tests (mtf/backtest.py) use this same code. Every level of candle k is made only from
candle k and the ones before it, and belongs to `end[k]`: the number of base candles that existed when k was complete.

Base candles: 5 minutes for 1H / 75m / 4H / D, one day for W / M. Prices in rupees, in today's shares.
"""
import datetime as dt
from types import SimpleNamespace as NS

import numpy as np

TF = ('1H', '75m', '4H', 'D', 'W', 'M')
MINUTES = {'1H': 60, '75m': 75, '4H': 240}
CAS = 20260803                # from this day normal trading of F&O stocks ends at 15:15; the close comes from the closing auction
SHORT = 0.5                   # a candle shorter than this part of its timeframe makes no pivots
GAPS = 0.1                    # a candle with more missing 5-minute candles than this makes no pivots
SWING = 3                     # candles on both sides of a swing high / low
VP_DAYS = {'1H': 5, '75m': 10, '4H': 20, 'D': 60, 'W': 250, 'M': 750}
BINS = 60
WEIGHT = {'1H': 1, '75m': 1, '4H': 1.5, 'D': 2, 'W': 2.5, 'M': 3}
LOGIC = (0, 20, 45, 70, 85, 100, 100, 100)
JOIN, WIDE = 0.08, 0.16       # levels this close / a zone at most this wide, in daily ATR
# level name -> (family, counted in the score)
PIV = ('Trad P', 'Trad R1', 'Trad S1', 'Trad R2', 'Trad S2', 'Trad R3', 'Trad S3', 'CPR TC', 'CPR BC',
       'Cam R1', 'Cam S1', 'Cam R2', 'Cam S2', 'Cam R3', 'Cam S3', 'Cam R4', 'Cam S4',
       'Fib R1', 'Fib S1', 'Fib R2', 'Fib S2', 'Fib R3', 'Fib S3', 'Woodie P', 'Woodie R1', 'Woodie S1', 'Woodie R2', 'Woodie S2',
       'DeMark P', 'DeMark R1', 'DeMark S1', 'Prev High', 'Prev Low', 'Prev Close')
CORE = ('Trad P', 'Trad R1', 'Trad S1', 'Trad R2', 'Trad S2', 'CPR TC', 'CPR BC', 'Cam R3', 'Cam S3', 'Cam R4', 'Cam S4', 'Prev High', 'Prev Low')
OTHER = {'ATR +1': 'atr', 'ATR -1': 'atr', 'ATR +2': 'atr', 'ATR -2': 'atr', 'POC': 'volume', 'VAH': 'volume', 'VAL': 'volume', 'VWAP': 'vwap',
         'Swing High 1': 'swing', 'Swing High 2': 'swing', 'Swing High 3': 'swing', 'Swing Low 1': 'swing', 'Swing Low 2': 'swing', 'Swing Low 3': 'swing'}
NAMES = PIV + tuple(OTHER)
FAMILY = dict.fromkeys(PIV, 'pivot') | OTHER
COUNTED = np.array([n in CORE or n in OTHER for n in NAMES])


# ---------------------------------------------------------------- base candles
def intraday(days, x, daily, index=False):
    """5-minute candles (bars.load) -> flat arrays; daily = clean rows (date, o, h, l, c, v) give the scale and the official close"""
    off = {int(r[0].replace('-', '')): r for r in daily}
    keep = np.array([d in off for d in days.tolist()], bool)
    days, x = days[keep], x[keep]
    n = len(days)
    x = x.astype('f8')
    x[x[:, :, 3] < 0] = np.nan
    if not index:
        x[days >= CAS, 72:] = np.nan                     # after 15:15 only the auction counts
    x[:, :, :4] /= 100
    close = np.array([off[d][4] for d in days.tolist()], float)
    last = np.full(n, np.nan)
    for i in range(n):
        ok = np.flatnonzero(np.isfinite(x[i, :, 3]))
        if len(ok):
            last[i] = x[i, ok[-1], 3]
    f = close / last                                     # split / bonus / demerger: the daily candles are already in today's shares
    near = np.abs(f - 1) < 0.03
    f = np.where(near | ~np.isfinite(f), 1.0, f)
    x[:, :, :4] *= f[:, None, None]
    x[:, :, 4] /= f[:, None]
    slot = np.tile(np.arange(75), n)
    di = np.repeat(np.arange(n), 75)
    y = x.reshape(-1, 5)
    ok = np.isfinite(y[:, 3])
    y = y[ok]
    return NS(o=y[:, 0], h=y[:, 1], l=y[:, 2], c=y[:, 3], v=y[:, 4], slot=slot[ok], di=di[ok], days=days, close=close,
              cas=(days >= CAS) & (not index))


def candles(b, tf, short=SHORT):
    """intraday candles of one timeframe from the base candles"""
    m = MINUTES[tf] // 5
    key = b.di * 100 + b.slot // m
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]]) if len(key) else np.empty(0, int)
    end = np.r_[first[1:], len(key)].astype(int) if len(first) else first
    o, c = b.o[first], b.c[end - 1].copy()
    h, l = np.maximum.reduceat(b.h, first), np.minimum.reduceat(b.l, first)
    v, k = np.add.reduceat(b.v, first), b.slot[first] // m
    di, size = b.di[first], np.minimum(75 - k * m, m)
    lastc = np.r_[di[1:] != di[:-1], True]
    trade = np.minimum(np.where(b.cas[di], 72, 75) - k * m, m)            # slots in which there was normal trading
    good = (size >= short * m) & (end - first >= (1 - GAPS) * trade)
    a = lastc & b.cas[di] & (k == 74 // m)                                 # the last candle takes the auction's close
    c[a] = b.close[di[a]]
    h[a], l[a] = np.maximum(h[a], c[a]), np.minimum(l[a], c[a])
    g = good
    return NS(tf=tf, o=o[g], h=h[g], l=l[g], c=c[g], v=v[g], end=end[g], di=di[g], k=k[g])


def day_base(rows):
    a = np.array([r[1:6] for r in rows], float)
    return NS(o=a[:, 0], h=a[:, 1], l=a[:, 2], c=a[:, 3], v=np.nan_to_num(a[:, 4]), days=[r[0] for r in rows])


def period(d, tf):
    y, m = int(d[:4]), int(d[5:7])
    return d[:7] if tf == 'M' else '%d-%02d' % dt.date(y, m, int(d[8:])).isocalendar()[:2]


def higher(b, tf, nextday=None):
    """candles of D / W / M from daily ones. nextday = the trading day after the last one: tells if the last period is over"""
    if tf == 'D':
        n = len(b.c)
        return NS(tf=tf, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v, end=np.arange(1, n + 1), di=np.arange(n))
    key = [period(d, tf) for d in b.days]
    first = np.array([i for i in range(len(key)) if i == 0 or key[i] != key[i - 1]], int)
    end = np.r_[first[1:], len(key)]
    c = NS(tf=tf, o=b.o[first], h=np.maximum.reduceat(b.h, first), l=np.minimum.reduceat(b.l, first), c=b.c[end - 1],
           v=np.add.reduceat(b.v, first), end=end, di=end - 1)
    if nextday is None or period(nextday, tf) == key[-1]:
        c = NS(tf=tf, **{k: getattr(c, k)[:-1] for k in ('o', 'h', 'l', 'c', 'v', 'end', 'di')})
    return c


# ---------------------------------------------------------------- levels
def atr(c, n=14):
    pc = np.r_[c.o[:1], c.c[:-1]]
    tr = np.maximum(c.h, pc) - np.minimum(c.l, pc)
    out = np.full(len(tr), np.nan)
    if len(tr) >= n:
        a = tr[:n].mean()
        out[n - 1] = a
        for i in range(n, len(tr)):
            a += (tr[i] - a) / n
            out[i] = a
    return out


def swings(v, side):
    """(price, candle from which it is known) of every swing high (side 1) / low (-1)"""
    w = 2 * SWING + 1
    if len(v) < w:
        return np.empty(0), np.empty(0, int)
    z = v * side
    win = np.lib.stride_tricks.sliding_window_view(z, w)
    i = np.flatnonzero((win[:, SWING] == win.max(1)) & (win[:, :SWING].max(1) < win[:, SWING])) + SWING    # of equal ones the first
    return v[i], i + SWING


def profile(h, l, v):
    """(POC, VAH, VAL): each candle's volume spread evenly from its low to its high"""
    lo, hi, tot = l.min(), h.max(), v.sum()
    if not tot > 0 or hi <= lo:
        return np.nan, np.nan, np.nan
    step = (hi - lo) / BINS
    a, b, w = (l - lo) / step, (h - lo) / step, np.maximum(h - l, step * 1e-3) / step
    d = v / w                                             # volume per bin inside the candle: sum of ramps, then differences
    b = np.maximum(b, a + 1e-3)
    e = np.arange(BINS + 1)
    cum = np.zeros(BINS + 1)
    for p, s in ((a, 1), (b, -1)):                        # integral of a ramp that starts at p
        j = np.minimum(p.astype(int), BINS)
        s0, s1 = np.bincount(j, d * s, BINS + 1), np.bincount(j, d * s * p, BINS + 1)
        c0, c1 = np.r_[0, np.cumsum(s0)[:-1]], np.r_[0, np.cumsum(s1)[:-1]]
        cum += e * c0 - c1
    vol = np.diff(cum)
    p = x = y = int(vol.argmax())
    t, need = vol[p], 0.7 * vol.sum()
    while t < need:
        u, q = (vol[y + 1] if y + 1 < BINS else -1), (vol[x - 1] if x else -1)
        if u < 0 and q < 0:
            break
        if u >= q:
            y += 1
            t += u
        else:
            x -= 1
            t += q
    return lo + (p + .5) * step, lo + (y + 1) * step, lo + x * step


def vwap(b, anchor):
    """running VWAP of the base candles, started again whenever anchor changes"""
    pv, v = np.cumsum((b.h + b.l + b.c) / 3 * b.v), np.cumsum(b.v)
    st = np.flatnonzero(np.r_[True, anchor[1:] != anchor[:-1]])
    at = st[np.searchsorted(st, np.arange(len(anchor)), 'right') - 1]
    p0, v0 = np.r_[0, pv][at], np.r_[0, v][at]
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(v > v0, (pv - p0) / (v - v0), np.nan)


def levels(c, base, vw, daystart=None, only=None):
    """matrix [candle, NAMES] of all levels + .atr, .trend, .width. base / vw: candles and VWAP that c.end counts in.
    daystart[i] = first base candle of session i (5-minute base). only = candles for which the slow volume profile is made"""
    O, H, L, C = c.o, c.h, c.l, c.c
    R, P, mid, w = H - L, (H + L + C) / 3, (H + L) / 2, (H + L + 2 * C) / 4
    tc = 2 * P - mid
    X = np.where(C < O, H + 2 * L + C, np.where(C > O, 2 * H + L + C, H + L + 2 * C))
    a, n = atr(c), len(C)
    cols = [P, 2 * P - L, 2 * P - H, P + R, P - R, H + 2 * (P - L), L - 2 * (H - P), np.maximum(tc, mid), np.minimum(tc, mid)]
    for k in (12, 6, 4, 2):
        cols += [C + R * 1.1 / k, C - R * 1.1 / k]
    for k in (.382, .618, 1):
        cols += [P + k * R, P - k * R]
    cols += [w, 2 * w - L, 2 * w - H, w + R, w - R, X / 4, X / 2 - L, X / 2 - H, H, L, C, C + a, C - a, C + 2 * a, C - 2 * a]
    vp = np.full((n, 3), np.nan)
    for k in (range(n) if only is None else only):
        e = c.end[k]
        if daystart is None:
            s = e - VP_DAYS[c.tf]
        else:
            i = c.di[k] - VP_DAYS[c.tf] + 1
            s = daystart[i] if i >= 0 else -1
        if s >= 0 and e > s:
            vp[k] = profile(base.h[s:e], base.l[s:e], base.v[s:e])
    cols += [vp[:, 0], vp[:, 1], vp[:, 2], vw[c.end - 1]]
    sw, ks = {}, np.arange(n)
    for side, v in ((1, H), (-1, L)):
        p, known = swings(v, side)
        j = np.searchsorted(known, ks, 'right')
        z = np.r_[np.nan, np.nan, np.nan, p]
        sw[side] = [z[j + 2], z[j + 1], z[j]]             # newest first
        cols += sw[side]
    up, dn = (sw[1][0] > sw[1][1]) & (sw[-1][0] > sw[-1][1]), (sw[1][0] < sw[1][1]) & (sw[-1][0] < sw[-1][1])
    M = np.stack(cols, 1)
    M[~(M > 0)] = np.nan
    return NS(M=M, atr=a, trend=up.astype(int) - dn.astype(int), width=100 * np.abs(tc - mid) / P, end=c.end, c=C, tf=c.tf)


def anchors(b5, bd):
    """VWAP of every timeframe: session (1H, 75m), week (4H) on 5-minute candles; month (D), quarter (W), year (M) on daily ones"""
    out = {}
    if b5 is not None and len(b5.c):
        iso = ['%s-%s-%s' % (str(d)[:4], str(d)[4:6], str(d)[6:]) for d in b5.days.tolist()]
        wk = np.array([int(period(d, 'W').replace('-', '')) for d in iso])
        out['1H'] = out['75m'] = vwap(b5, b5.di)
        out['4H'] = vwap(b5, wk[b5.di])
    ym = np.array([int(d[:4]) * 12 + int(d[5:7]) - 1 for d in bd.days])
    out['D'], out['W'], out['M'] = vwap(bd, ym), vwap(bd, ym // 3), vwap(bd, ym // 12)
    return out


def starts(b5):
    return np.searchsorted(b5.di, np.arange(len(b5.days)))


# ---------------------------------------------------------------- zones
def merge(p, atr_d):
    """sorted prices -> index of the zone of each"""
    z, k, a, last = np.empty(len(p), int), -1, 0.0, -1e18
    for i, v in enumerate(p.tolist()):
        if v - last > JOIN * atr_d or v - a > WIDE * atr_d:
            k += 1
            a = v
        z[i] = k
        last = v
    return z


FAMS = ('pivot', 'volume', 'vwap', 'swing', 'atr')


def raw_scores(z, tf, fam):
    """(logic, timeframe) score of each zone; tf / fam = numbers of the level's timeframe and family"""
    n = z[-1] + 1
    T, F = np.zeros((n, 6), bool), np.zeros((n, len(FAMS)), bool)
    T[z, tf] = True
    F[z, fam] = True
    w = T @ np.array([WEIGHT[t] for t in TF]) - .5 * (T[:, 0] & T[:, 1])
    return np.array(LOGIC)[F.sum(1)], 100 * np.minimum(1, w / 6), T, F


def zones(p, tf, fam, atr_d, draws=300, seed=1):
    """zones of one script at one moment. The last factor is the chance cut: each (timeframe, family) group is moved by a
    random distance `draws` times; part = how often a zone in the same area scored less than this one"""
    o = np.argsort(p)
    p, tf, fam = p[o], tf[o], fam[o]
    z = merge(p, atr_d)
    L, T, tm, fm = raw_scores(z, tf, fam)
    first = np.flatnonzero(np.r_[True, z[1:] != z[:-1]])
    lo, hi = p[first], p[np.r_[first[1:], len(p)] - 1]
    s = np.sqrt(L * T)
    r, g = np.random.default_rng(seed), tf * 10 + fam
    at, sc = [], []
    for _ in range(draws):
        q = p + r.uniform(-1.5, 1.5, 60)[g] * atr_d
        j = np.argsort(q)
        q = q[j]
        y = merge(q, atr_d)
        a, b, _, _ = raw_scores(y, tf[j], fam[j])
        f = np.flatnonzero(np.r_[True, y[1:] != y[:-1]])
        at.append((q[f] + q[np.r_[f[1:], len(q)] - 1]) / 2)
        sc.append(np.sqrt(a * b))
    at, sc = np.concatenate(at), np.concatenate(sc)
    j = np.argsort(at)
    at, sc = at[j], sc[j]
    mid = (lo + hi) / 2
    i0, i1 = np.searchsorted(at, mid - .5 * atr_d), np.searchsorted(at, mid + .5 * atr_d)
    part = np.array([(sc[a:b] < v - 1e-9).mean() if b > a else 0 for a, b, v in zip(i0, i1, s)])
    return NS(lo=lo, hi=hi, logic=L, tfs=T, raw=s, score=s * part, T=tm, F=fm, n=np.bincount(z), z=z, order=o)


def stack(sets):
    """{tf: one row of levels} -> prices, timeframe numbers, family numbers, names (only the levels that count)"""
    p, t, f, nm = [], [], [], []
    for k, row in sets.items():
        for n, v, ok in zip(NAMES, row, COUNTED):
            if ok and np.isfinite(v):
                p.append(v)
                t.append(TF.index(k))
                f.append(FAMS.index(FAMILY[n]))
                nm.append(n)
    return np.array(p), np.array(t, int), np.array(f, int), nm
