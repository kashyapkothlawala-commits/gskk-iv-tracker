"""Test of the Trade Planner (docs/planner.html): does an opening-range breakout pay, and are the page's odds right?

  python tools/backtest_orb.py fetch <folder> [minutes]   5-minute candles of every F&O stock from Angel One (secrets in
                                                  the environment; a second run only gets what is missing)
  python tools/backtest_orb.py test <folder>      prints totals only

Runs on GitHub too: Actions -> ORB backtest. The candles stay in the Actions cache, never in the public repo.

Opening range = high and low of 09:15-09:30. A trade is taken on the first break of the day only, and closed at 15:15.
Entry 'touch' = a stop order at the edge of the range; 'close' = the open after the first 5-minute close beyond it.
When one candle holds both the stop and the target, the stop counts; when one candle breaks
both sides of the range, 'touch' books a full loss, because the order was filled and then stopped. Result in R (1 R = entry to stop) and in % of the
price, after costs. Limit of the test: the stocks are today's F&O list, so stocks that left it are missing.
"""
import datetime as dt
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
FROM, END = dt.date(2021, 1, 1), dt.date(2026, 12, 23)
SAMPLE = 60                # stocks, picked at random (fixed seed): Angel allows only about 25 of these calls a minute
CHUNK = 95                 # Angel gives at most 100 days of 5-minute candles per call
BARS = 75                  # 09:15 ... 15:25
OR = 3                     # candles in the opening range
OUT = 72                   # candles until 15:15: the close of the last one ends the trade. Since 3 August 2026 normal trading in
                           # F&O shares stops there (closing auction), so later candles are not used
COST = 0.065               # % of the price for a round trip in stock futures: STT, exchange fee, stamp duty, GST, brokerage
MIN_DAYS = 150             # a stock with fewer days (just listed, or not in the sample) is left out
SPLIT = '2024-01-01'       # rules are compared on the years before, and checked on the years after


# ---------------------------------------------------------------- candles
def fetch(folder, minutes):
    """newest months of every stock first, so a run that ends early still has all stocks. Finished parts are kept.
    Run it after the market closes: Angel refuses many of these calls while the live programs use the same account."""
    from fetch_iv import Angel, load_master
    import bse
    api = Angel()
    api.login()
    spot, fo = load_master()[2], set(bse.fo_names())
    stocks = sorted((n, t) for n, t in spot.items() if t and n in fo and not t.startswith('999'))
    np.random.default_rng(7).shuffle(stocks)
    stocks = stocks[:SAMPLE]
    t0, gap, streak, why, calls = time.time(), 2.0, 0, {}, 0
    gone, log = set(), []          # gone = not listed yet at that time, so no older part either
    edges, b = [], END
    while b >= FROM:
        edges.append((max(FROM, b - dt.timedelta(days=CHUNK)), b))
        b -= dt.timedelta(days=CHUNK + 1)
    try:
        for a, b in edges:
            part = os.path.join(folder, a.isoformat())
            os.makedirs(part, exist_ok=True)
            for s, token in stocks:
                path = os.path.join(part, s.replace('&', '_') + '.npz')
                if s in gone or os.path.exists(path) and len(np.load(path)['d']):
                    continue
                empty = 0
                for i in range(6):
                    if time.time() - t0 > minutes * 60:
                        return
                    api.pace('candle', gap)
                    calls += 1
                    r = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
                        'exchange': 'NSE', 'symboltoken': token, 'interval': 'FIVE_MINUTE',
                        'fromdate': a.strftime('%Y-%m-%d 09:15'), 'todate': b.strftime('%Y-%m-%d 15:30')}, tries=1)
                    n = len(r.get('data') or [])
                    log.append('%.1f:%s' % (time.time() - t0, n if r.get('status') else 'x'))
                    if r.get('status') and (n or empty == 2):
                        streak += 1
                        if streak >= 15:                     # going well: a little faster again
                            gap, streak = max(1.2, gap * 0.85), 0
                        break
                    if r.get('status'):                      # Angel also answers "no data" when it is busy: ask again
                        empty += 1
                        time.sleep(1)
                        continue
                    m = str(r.get('message') or r)[:70]
                    why[m] = why.get(m, 0) + 1
                    gap, streak = min(4, gap * 1.2), 0
                    time.sleep(2 + 2 * i)
                else:
                    continue                                 # asked for again in the next run
                if not n:
                    gone.add(s)
                    continue
                days = {}
                for c in r.get('data') or []:
                    i = (int(c[0][11:13]) * 60 + int(c[0][14:16]) - 555) // 5
                    if 0 <= i < BARS:
                        days.setdefault(c[0][:10], np.full((BARS, 5), np.nan, 'f4'))[i] = c[1:6]
                d = sorted(days)
                np.savez_compressed(path, d=np.array(d, dtype='U10'), x=np.stack([days[i] for i in d]) if d else np.empty((0, BARS, 5), 'f4'))
            print(a, 'to', b, len(os.listdir(part)), 'stocks,', calls, 'calls,', round(time.time() - t0), 's, gap %.2f' % gap, flush=True)
    finally:
        print('calls (second:candles, x = refused):', ' '.join(log[:150]))
        n = sum(len(f) for _, _, f in os.walk(folder))
        print('%d of %d parts, %d calls in %d s, gap %.2f, refused: %s' % (n, len(edges) * len(stocks), calls, time.time() - t0, gap, why))


def load(folder):
    """{symbol: (days, candles[day, bar, ohlcv], usual daily range % known before the day)}; full days only"""
    out, gaps = {}, []
    parts = sorted(p for p in os.listdir(folder) if os.path.isdir(os.path.join(folder, p)))      # by start date
    for f in sorted({f for p in parts for f in os.listdir(os.path.join(folder, p))}):
        z = [np.load(q) for q in (os.path.join(folder, p, f) for p in parts) if os.path.exists(q)]
        d, x = np.concatenate([v['d'] for v in z]), np.concatenate([v['x'] for v in z]).astype('f8')
        if len(d):
            gaps.append((~np.isfinite(x[:, :, 3])).mean(0) * 100)
            if len(gaps) == 1:
                print(f, len(d), 'days, bars per day', list(zip(d[-12:], np.isfinite(x[-12:, :, 3]).sum(1))))
        ok = np.isfinite(x[:, :OUT, 3]).all(1)
        d, x = d[ok], x[ok]
        if len(d) < MIN_DAYS:
            continue
        hi, lo, c = np.nanmax(x[:, :, 1], 1), np.nanmin(x[:, :, 2], 1), x[:, OUT - 1, 3]
        pc = np.r_[np.nan, c[:-1]]
        gap = np.abs(x[:, 0, 0] / pc - 1)
        pc = np.where(gap < 0.2, pc, x[:, 0, 0])             # a split between two days is not a move
        tr = 100 * (np.fmax(hi, pc) - np.fmin(lo, pc)) / c
        atr = np.full(len(d), np.nan)
        atr[14:] = np.lib.stride_tricks.sliding_window_view(tr, 14).mean(1)[:-1]
        out[f[:-4]] = d, x, atr
    print('% of days without the candle:', {'%02d:%02d' % divmod(555 + 5 * i, 60): round(float(v), 1) for i, v in enumerate(np.mean(gaps, 0)) if v > 0.5})
    return out


# ---------------------------------------------------------------- breakout test
def trades(x, how):
    """first break of every day -> day, side, candle of the entry, entry price, opening high and low"""
    H, Lo = x[:, :OR, 1].max(1), x[:, :OR, 2].min(1)
    b = x[:, OR:OUT - 6]                                     # no new trade in the last half hour before 15:15
    up = b[:, :, 1] > H[:, None] if how == 'touch' else b[:, :, 3] > H[:, None]
    dn = b[:, :, 2] < Lo[:, None] if how == 'touch' else b[:, :, 3] < Lo[:, None]
    none = b.shape[1]
    iu, idn = (np.where(v.any(1), v.argmax(1), none) for v in (up, dn))
    day = np.flatnonzero((np.minimum(iu, idn) < none) & (H > Lo))
    i = np.minimum(iu, idn)[day] + OR
    side = np.where((iu < idn)[day] | (iu == idn)[day] & (x[day, i, 0] >= Lo[day]), 1, -1)    # both in one candle: a loss either way
    if how == 'touch':
        edge, op = np.where(side > 0, H[day], Lo[day]), x[day, i, 0]
        px = np.where(side > 0, np.maximum(edge, op), np.minimum(edge, op))    # opened beyond the edge: the open
    else:
        i = i + 1
        px = x[day, i, 0]
    return day, side, i, px, H[day], Lo[day]


def run(x, day, side, i, px, sl, tg):
    """exit price of each trade: stop, target or 15:15. code: -1 stop, 1 target, 0 time"""
    n = np.arange(OUT)[None]
    b = x[day, :OUT]
    live = n >= i[:, None]
    hs = np.where(side[:, None] > 0, b[:, :, 2] <= sl[:, None], b[:, :, 1] >= sl[:, None]) & live
    ht = np.where(side[:, None] > 0, b[:, :, 1] >= tg[:, None], b[:, :, 2] <= tg[:, None]) & live
    a, t = (np.where(v.any(1), v.argmax(1), 999) for v in (hs, ht))
    code = np.where((a == 999) & (t == 999), 0, np.where(a <= t, -1, 1))
    op = x[day, np.minimum(a, OUT - 1), 0]
    gapped = (a > i) & ((op - sl) * side < 0)                # opened beyond the stop: filled at the open
    out = np.where(code == 1, tg, np.where(code == -1, np.where(gapped, op, sl), x[day, OUT - 1, 3]))
    return out, code


def line(name, r, pct, code, days):
    old = days < SPLIT
    s = '%-34s' % name
    for m in (old, ~old):
        p = pct[m]
        if len(p) < 50:
            s += ' | n %6d' % len(p)
            continue
        # days are the unit: trades of one day move together
        u, k = np.unique(days[m], return_inverse=True)
        dm = np.bincount(k, p) / np.bincount(k)
        s += ' | n %6d win %4.1f%% tgt %4.1f%% sl %4.1f%%  before cost %+.3f%%  after %+.3f%% (t %+.1f) %+.3fR' % (
            m.sum(), 100 * (p > 0).mean(), 100 * (code[m] == 1).mean(), 100 * (code[m] == -1).mean(), p.mean() + COST, p.mean(),
            dm.mean() / dm.std() * len(dm) ** .5, r[m].mean())
    print(s)


def breakout(D):
    for how in ('touch', 'close'):
        T = [(s, *trades(x, how)) for s, (d, x, a) in D.items()]
        for stop in ('mid', 'far'):
            for rr in (1, 1.5, 2, 3, 99):
                P, R, C, Y, W, S = [], [], [], [], [], []
                for s, day, side, i, px, H, Lo in T:
                    d, x, atr = D[s]
                    sl = (H + Lo) / 2 if stop == 'mid' else np.where(side > 0, Lo, H)
                    risk = np.abs(px - sl)
                    ok = risk / px > 0.001
                    day, side, i, px, sl, risk = (v[ok] for v in (day, side, i, px, sl, risk))
                    out, code = run(x, day, side, i, px, sl, px + side * rr * risk)
                    p = 100 * side * (out / px - 1) - COST
                    P.append(p); R.append(p / (100 * risk / px)); C.append(code); Y.append(d[day]); S.append(side)
                    W.append((100 * (H - Lo) / Lo)[ok] / atr[day])
                P, R, C, Y, W, S = map(np.concatenate, (P, R, C, Y, W, S))
                tag = '%s, stop %s, target %s' % (how, stop, 'none' if rr == 99 else '%gR' % rr)
                line(tag, R, P, C, Y)
                if rr in (2, 99) and stop == 'far':
                    line('   up', R[S > 0], P[S > 0], C[S > 0], Y[S > 0])
                    line('   down', R[S < 0], P[S < 0], C[S < 0], Y[S < 0])
                    for lo, hi in ((0, .3), (.3, .5), (.5, .8), (.8, 9)):
                        m = (W >= lo) & (W < hi)
                        line('   range %.1f-%.1f of usual day' % (lo, hi), R[m], P[m], C[m], Y[m])
                    for y in sorted({v[:4] for v in np.unique(Y)}):
                        m = np.char.startswith(Y, y)
                        print('     ', y, 'after cost %+.3f%%' % P[m].mean(), 'n', m.sum())


# ---------------------------------------------------------------- the page's odds
KNOTS = [570, 600, 660, 720, 780, 840, 870, 900]              # minutes of the day
NODES = ((-3 ** .5, 1 / 6), (0, 2 / 3), (3 ** .5, 1 / 6))     # three kinds of day (calm, usual, wild): Gauss-Hermite points


def odds(a, b, v, w):
    """a random walk until 15:15 with variance v, which differs from day to day (log spread w):
    (target b above first, stop a below first), series for two walls. Same as odds() on the page"""
    n = np.arange(1, 40)[:, None]
    W, up, dn = a + b, 0, 0
    sa, sb = (2 / np.pi * (-1.0) ** n / n * np.sin(n * np.pi * k / W) for k in (a, b))
    for z, p in NODES if w else ((0, 1),):
        e = np.exp(-(n * np.pi / W) ** 2 * v * np.exp(w * z) / 2)
        up, dn = up + p * np.clip(a / W + (sa * e).sum(0), 0, 1), dn + p * np.clip(b / W + (sb * e).sum(0), 0, 1)
    return up, dn


def tries(D, old, times):
    """random trades (stop and target in usual day ranges) and what happened to them"""
    rng, Q = np.random.default_rng(1), []
    for d, x, atr in D.values():
        day = np.flatnonzero(np.isfinite(atr) & ((d < SPLIT) == old))
        if not len(day):
            continue
        for m in times:
            i = np.full(len(day), (m - 555) // 5)
            side = rng.choice([1, -1], len(day))
            a, b = rng.uniform(.1, .8, len(day)), rng.uniform(.1, 1.6, len(day))
            px = x[day, i, 0]
            u = px * atr[day] / 100
            _, code = run(x, day, side, i, px, px - side * a * u, px + side * b * u)
            Q.append(np.c_[np.full(len(day), m), a, b, code])
    return np.concatenate(Q)


def fit(D):
    """on the years before SPLIT: the variance still to come at each time and the day-to-day spread that best explain the results"""
    T, best = tries(D, True, KNOTS), None
    for w in (0, .4, .8, 1.2, 1.6):
        tot, left = 0, []
        for m in KNOTS:
            q = T[T[:, 0] == m][::2]
            f = []
            grid = np.geomspace(.004, .4, 24)
            for v in grid:
                t, s = odds(q[:, 1], q[:, 2], v, w)
                p = np.where(q[:, 3] == 1, t, np.where(q[:, 3] == -1, s, 1 - t - s))
                f.append(-np.log(np.clip(p, .002, 1)).mean())
            k = min(max(int(np.argmin(f)), 1), len(grid) - 2)
            c = np.polyfit(np.log(grid[k - 1:k + 2]), f[k - 1:k + 2], 2)          # bottom of the curve between grid points
            left.append([m, round(float(np.exp(-c[1] / 2 / c[0])), 4)])
            tot += min(f)
        print('spread %.1f, misfit %.4f' % (w, tot / len(KNOTS)))
        if best is None or tot < best[0]:
            best = tot, w, left + [[915, 0]]
    print('for the page: SPREAD', best[1], 'LEFT', best[2])
    return best[1:]


def calibrate(D, w, left):
    T = tries(D, False, [575, 590, 615, 645, 690, 750, 810, 855])                 # other times than the fit
    t, v = zip(*left)
    pt, ps = odds(T[:, 1], T[:, 2], np.interp(T[:, 0], t, v), w)
    for nm, p, k in (('target first', pt, 1), ('stop first', ps, -1), ('neither', 1 - pt - ps, 0)):
        for tag, z in (('all', T[:, 0] > 0), ('till 10:15', T[:, 0] <= 615), ('later', T[:, 0] > 615)):
            print('%-12s %-10s (page says -> happened):' % (nm, tag), '  '.join(
                '%.0f%%->%.0f%% (%d)' % (100 * p[m].mean(), 100 * (T[m, 3] == k).mean(), m.sum())
                for lo in np.arange(0, 1, .1) for m in [z & (p >= lo) & (p < lo + .1)] if m.sum() > 300))


def main():
    what, folder = sys.argv[1:3]
    if what == 'fetch':
        return fetch(folder, float(sys.argv[3]) if len(sys.argv) > 3 else 100)
    D = load(folder)
    if not D:
        raise SystemExit('no candles yet')
    print(len(D), 'stocks,', sum(len(v[0]) for v in D.values()), 'stock days,', min(v[0][0] for v in D.values()), 'to', max(v[0][-1] for v in D.values()))
    breakout(D)
    old = sum((v[0] < SPLIT).sum() for v in D.values())
    if old < 1000:
        print('odds not checked: only %d stock days before %s' % (old, SPLIT))
        return
    calibrate(D, *fit(D))


if __name__ == '__main__':
    sys.exit(main())
