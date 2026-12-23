"""Backtest of ATM straddles bought at the close for 1-3 days: expiry week, date cycles of a stock, W.D. Gann days.

  python collector/store.py pull && python collector/backtest_overnight.py        (needs numpy)

Prints totals only: the Actions log is public. Needs docs/data: px/ (daily candles since 2011), sym/, old/vol.json
and old/jodi.json (closing straddle, % of the price). There are no old prices of single strikes, so
 - entry: the real ATM straddle of the current month where the JODI sheet has it, else Black-Scholes from the ATM IV.
   In the last 4 days before expiry both sheets often already show the NEXT month. Those days use the IV with the
   time value that the real current-month straddles of other expiry weeks had (LEFT)
 - exit: Black-Scholes at the same strike with the IV of the exit day; the real payoff on expiry day
 - time runs in trading days, a night is a quarter of a day; costs as in paper_calls.py
 - profit / loss in % of the premium paid = the most the trade can lose
A cycle or a Gann day is found only with candles from before the entry, so every year is a test on unseen data.
t = average / its error, counting each day once (stocks move together): below 2 can be luck.
"""
import bisect
import datetime as dt
import math
import os

import numpy as np

import paper_calls as P
import strategy_calls as S
from build_analytics import DATA, load_iv, load_json, load_px, load_results, next_expiry, true_range
from build_traps import trading_days

LEFT = {0: 0, 1: 0.6, 2: 2.5, 3: 3.3, 4: 4.05}     # trading days of time value in the real straddles
NIGHT = 0.25
YEARS5 = 1240
PERIODS = (('2019', '2022'), ('2022', '2025'), ('2025', '2099'))
SUN = [(3, 21), (5, 6), (6, 21), (8, 7), (9, 23), (11, 7), (12, 22), (2, 4)]      # sun at 0, 45, 90 ... degrees


def ncdf(x):
    return 0.5 * (1 + np.vectorize(math.erf)(x / math.sqrt(2)))


def straddle(s, k, days, iv):
    """price with `days` trading days of time value"""
    t = np.maximum(days, 1e-6) / 252
    q = iv * np.sqrt(t)
    d = np.log(s / k) / q + q / 2
    return np.where(days <= 0, np.abs(s - k), 2 * (s * ncdf(d) - k * ncdf(d - q)) - s + k)


def rolling(x, n):
    """mean of the last n values up to each one"""
    c = np.cumsum(np.insert(np.nan_to_num(x), 0, 0))
    out = np.full(len(x), np.nan)
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def zscore(k, n, p):
    return (k - n * p) / np.sqrt(np.maximum(n * p * (1 - p), 1e-9))


def repeat(ev, key, want, width):
    """how unusual the event rate of the last 5 years is on days whose key is within `width` of want[j] (j = entry day)"""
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
    """years (up to 12) with an event within a trading day of the same date: z-score, share, years"""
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
    base = np.cumsum(near) / np.arange(1, n + 1)
    return zscore(k, np.maximum(c, 1), np.roll(base, 2)), k / np.maximum(c, 1), c


def pivots(hi, lo, w):
    """[(candle, price, candle where it is known)] highest high / lowest low of w candles on both sides"""
    out = []
    for i in range(w, len(hi) - w):
        if hi[i] == hi[i - w:i + w + 1].max():
            out.append((i, hi[i], i + w))
        elif lo[i] == lo[i - w:i + w + 1].min():
            out.append((i, lo[i], i + w))
    return out


def gann(ords, target, piv, close):
    """per candle j: hits of 90-degree counts and of all counts on the next trading day; price on a 90-degree level"""
    n = len(ords)
    g90, gall, sq = np.zeros(n), np.zeros(n), np.zeros(n, bool)
    main, every = {90, 180, 270, 360, 450, 540, 630, 720}, {30, 45, 60, 72, 90, 120, 135, 144, 180, 225, 240, 270, 288, 315, 360}
    for i, price, known in piv:
        a = np.arange(known, n)
        age = target[a] - ords[i]
        g90[a] += np.isin(age, list(main))
        gall[a] += np.isin(age, list(every))
    known = sorted((k, p) for _, p, k in piv)
    ks = [k for k, _ in known]
    for j in range(n):
        m = bisect.bisect_right(ks, j)
        if m:
            deg = (math.sqrt(close[j]) - math.sqrt(known[m - 1][1])) / 0.5      # 0.5 = 90 degrees on the square of nine
            step = 0.5 * 2 * math.sqrt(close[j]) / close[j]
            sq[j] = abs(deg - round(deg)) * step < 0.0025 and round(deg) != 0
    return g90, gall, sq


def load():
    iv, px = load_iv(), load_px()
    old = {k: load_json(os.path.join(DATA, 'old', k + '.json')) for k in ('vol', 'jodi')}
    end = dt.date.fromisoformat(px['NIFTY'][-1][0])
    tdays, res = trading_days(px, iv, end), load_results(end)
    pos = {d.isoformat(): i for i, d in enumerate(tdays)}
    exp = {d.isoformat(): next_expiry(d, tdays) for d in tdays}
    left = {d: pos[e.isoformat()] - pos[d] for d, e in exp.items() if e.isoformat() in pos}
    vol, jodi = {}, {}
    for s in set(px) - {'INDIAVIX'}:
        raw = (iv.get(s) or {}).get('raw') or {}
        vol[s] = {**((iv.get(s) or {}).get('slots') or {}).get('15:25', {}), **old['vol'].get(s, {})}
        p = dict(raw.get('px') or [])
        jodi[s] = {**{t[:10]: 100 * v / p[t] for t, v in raw.get('st') or [] if t[11:] == '15:25' and v and p.get(t)}, **old['jodi'].get(s, {})}
    # is the JODI of a day in the last 4 days the current month? (all scripts together, against the IV)
    cur = {}
    for d, l in left.items():
        if 1 <= l <= 4:
            r = [(jodi[s][d] / 0.798 / vol[s][d]) ** 2 * 252 for s in vol if vol[s].get(d) and jodi[s].get(d)]
            cur[d] = len(r) > 30 and np.median(r) < 1.6 * LEFT[l]
        else:
            cur[d] = l >= 5
    return px, vol, jodi, res, tdays, pos, left, cur


def panel():
    px, vol, jodi, res, tdays, pos, left, cur = load()
    cols = []
    for s in sorted(vol):
        rows = px[s]
        if len(rows) < 300:
            continue
        o, h, l, c = (np.array([r[k] or r[4] for r in rows], float) for k in (1, 2, 3, 4))
        v = np.array([(r[5] if len(r) > 5 else 0) or 0 for r in rows], float)
        d = [r[0] for r in rows]
        n = len(d)
        dd = [dt.date.fromisoformat(x) for x in d]
        ords = np.array([x.toordinal() for x in dd])
        nxt = np.append(ords[1:], ords[-1] + 1)
        nd = [dt.date.fromordinal(int(x)) for x in nxt]
        tr = np.array([true_range(h[i], l[i], c[i], c[i - 1] if i else None) or 0 for i in range(n)])
        a20, a5 = rolling(tr, 20), rolling(tr, 5)
        pa = np.roll(a20, 1)
        gap = np.append(0, 100 * (o[1:] / c[:-1] - 1))
        heavy, gapy = tr >= 1.75 * pa, np.abs(gap) >= np.maximum(1, 0.5 * pa)
        ev = np.nan_to_num(heavy | gapy).astype(float)
        dl = np.array([left.get(x, 99) for x in d])
        nl = np.append(dl[1:], 99)
        dom = np.array([x.day for x in dd])
        z1, r1, n1 = repeat(ev, dom, np.array([x.day for x in nd]), 0)
        z3, r3, n3 = repeat(ev, dom, np.array([x.day for x in nd]), 1)
        zl, rl, nl_ = repeat(ev, dl, nl, 0)
        zy, ry, ny = yearly(ev, ords, nxt)
        big, small = gann(ords, nxt, pivots(h, l, 60), c), gann(ords, nxt, pivots(h, l, 20), c)
        sun = np.array([any(abs((x - dt.date(x.year, m, y)).days) <= 1 for m, y in SUN) for x in nd])
        # volatility of each close: JODI where it is the current month, else the IV sheet
        n0 = np.array([LEFT.get(x, x) for x in dl], float)
        J = np.array([jodi[s].get(x) if cur.get(x) else np.nan for x in d], dtype=float)
        V = np.array([vol[s].get(x) or np.nan for x in d], float) / 100
        jv = J / 79.8 / np.sqrt(np.maximum(n0, 0.1) / 252)
        V[(V < 0.03) | (V > 2.5)] = np.nan
        jv[(jv < 0.03) | (jv > 2.5) | (np.abs(np.log(jv / np.where(np.isnan(V), jv, V))) > 0.6)] = np.nan
        real = (~np.isnan(jv)) & (dl <= 4)
        e = np.where(real | np.isnan(V), jv, V)
        rd = [x for x, _ in res.get(s, [])]
        rn = np.array([(pos.get(rd[k].isoformat(), 10 ** 6) if (k := bisect.bisect_left(rd, x)) < len(rd) else 10 ** 6) - pos.get(x.isoformat(), 0) for x in dd])
        since = np.array([(x - rd[k - 1]).days if (k := bisect.bisect_left(rd, x)) else 999 for x in dd])
        out = {'d': np.array(d), 'left': dl, 'real': real, 'real1': np.append(real[1:], False), 'iv': e, 'res': rn, 'since': since}
        p0 = straddle(c, c, n0, e)
        prem = lambda p, sp: P.COST_PREM * p + 2 * P.COST_SPOT * sp
        ok1 = np.append(np.abs(c[1:] / c[:-1] - 1) < 0.3, False)
        for m in (1, 2, 3):
            f = np.minimum(np.arange(n) + m, n - 1)
            chg = np.where(real[f] & real, jv[f] / jv, V[f] / V)
            chg = np.where(np.isnan(chg), np.where(np.isnan(jv[f] / jv), 1, jv[f] / jv), chg)
            iv1 = e * np.clip(chg, 0.6, 1.7)
            after = np.where(dl - m >= 0, np.array([LEFT.get(x, x) for x in dl - m], float), np.nan)
            p1 = straddle(c[f], c, after, iv1)
            out['c%d' % m] = np.where((dl >= m) & ok1 & (np.arange(n) + m < n), 100 * (p1 - p0 - prem(p0, c) - prem(p1, c[f])) / p0, np.nan)
            if m == 1:
                po = straddle(o[f], c, after + (1 - NIGHT) * (n0 - after), e * np.sqrt(np.clip(chg, 0.6, 1.7)))
                out['o1'] = np.where((dl >= 1) & ok1, 100 * (po - p0 - prem(p0, c) - prem(po, o[f])) / p0, np.nan)
        out['mix'] = np.where(out['o1'] >= 20, out['o1'], out['c1'])
        est = 100 * e * S.RANGE
        prevhi, prevlo = np.roll(h, 1), np.roll(l, 1)
        rng = h - l
        out.update(heavy=np.append(heavy[1:], False), gapy=np.append(gapy[1:], False), over=np.append(tr[1:], 0) > est, base=np.nan_to_num(np.cumsum(ev) / np.arange(1, n + 1)),
                   r=est / a20, r2=np.fmax(est / a20, np.append(9, (est / a20)[:-1])), a=a5 / a20, today=tr / pa, vx=v / np.maximum(rolling(v, 20), 1), gap=np.abs(gap) / pa,
                   nr7=np.array([i >= 7 and rng[i] == rng[i - 6:i + 1].min() for i in range(n)]), inside=(h < prevhi) & (l > prevlo),
                   out20=np.array([i >= 20 and (c[i] > h[i - 20:i].max() or c[i] < l[i - 20:i].min()) for i in range(n)]),
                   ivup=np.append(0, 100 * (V[1:] / V[:-1] - 1)), conf=((c > prevhi) | (c < prevlo)) & (tr >= pa),
                   z1=z1, r1=r1, n1=n1, z3=z3, r3=r3, zl=zl, rl=rl, zy=zy, ry=ry, ny=ny,
                   g90=big[0] > 0, gall=big[1] > 0, clu=small[1] >= 2, sq=big[2], sun=sun, wd=np.array([x.weekday() for x in dd]))
        for k in ('g90', 'gall', 'clu', 'sun'):       # a Gann day today or yesterday (the arrays look at the next day)
            out['on_' + k] = np.roll(out[k], 1) | np.roll(out[k], 2)
        keep = (out['d'] >= '2019-06') & ~np.isnan(e) & ~np.isnan(a20) & ok1 & (dl >= 1) & (dl < 40)
        cols.append({k: x[keep] for k, x in out.items()})
    return {k: np.concatenate([c[k] for c in cols]) for k in cols[0]}


def stat(D, m, k):
    o = []
    for a, b in PERIODS:
        q = m & (D['d'] >= a) & (D['d'] < b) & ~np.isnan(D[k])
        x = D[k][q]
        if len(x) < 20:
            o.append('n %6d %28s' % (len(x), ''))
            continue
        _, i = np.unique(D['d'][q], return_inverse=True)
        day = np.bincount(i, x - x.mean())
        if len(day) < 8:
            o.append('n %6d on %d days %18s' % (len(x), len(day), ''))
            continue
        o.append('n %6d win %4.1f avg %5.1f t %5.1f' % (len(x), 100 * (x > 0).mean(), x.mean(), x.mean() / math.sqrt((day ** 2).sum()) * len(x)))
    return ' | '.join(o)


def best(D, m, top):
    """the `top` cheapest scripts of each day among m"""
    i = np.where(m)[0]
    i = i[np.lexsort((D['r'][i], D['d'][i]))]
    d = D['d'][i]
    first = np.searchsorted(d, d)
    out = np.zeros(len(m), bool)
    out[i[np.arange(len(i)) - first < top]] = True
    return out


def rate(D, m, k):
    return ' | '.join('%5.1f%%' % (100 * D[k][q].mean()) if (q := m & (D['d'] >= a) & (D['d'] < b)).sum() > 20 else '   -  ' for a, b in PERIODS)


def main():
    D = panel()
    quiet = (D['res'] > 3) & (D['since'] >= 3)
    week = D['left'] <= 4
    sets = {'any day': quiet, 'cheap 0.9': D['r'] <= .9, 'cheap 0.8': D['r'] <= .8, 'cheap 0.7': D['r'] <= .7, 'squeeze (5d < 0.7 x 20d)': D['a'] <= .7, 'narrowest of 7 days': D['nr7'], 'inside day': D['inside'],
            'moved 1.5x today': D['today'] >= 1.5, 'moved 2x today': D['today'] >= 2, 'moved 2.5x today': D['today'] >= 2.5, 'moved 2x, volume 3x': (D['today'] >= 2) & (D['vx'] >= 3), 'volume 3x, small move': (D['today'] < 1.2) & (D['vx'] >= 2.5),
            'gap today': D['gap'] >= .8, '20-day breakout': D['out20'], 'breakout + 1.5x move': D['out20'] & (D['today'] >= 1.5), 'IV up 8% today': D['ivup'] >= 8, 'IV down 8% today': D['ivup'] <= -8,
            'cycle: day of month z2': (D['z1'] >= 2) & (D['n1'] >= 20), 'cycle: day of month z3': (D['z1'] >= 3) & (D['n1'] >= 20), 'cycle: day of month +-1 z3': D['z3'] >= 3, 'cycle: days to expiry z3': D['zl'] >= 3,
            'cycle: same date each year z2': (D['zy'] >= 2) & (D['ny'] >= 5), 'cycle: same date, 80% of years': (D['ry'] >= .8) & (D['ny'] >= 6), 'cycle: any z3': np.maximum.reduce([D['z1'], D['z3'], D['zl'], D['zy']]) >= 3, 'cycle: any two z2': sum((D[k] >= 2).astype(int) for k in ('z1', 'zl', 'zy')) >= 2,
            'gann 90 of big pivot tomorrow': D['g90'], 'gann any count tomorrow': D['gall'], 'gann cluster tomorrow': D['clu'], 'gann sun degree tomorrow': D['sun'], 'gann square-of-9 price': D['sq'],
            'confirmation only (no gann)': D['conf'] & ~D['on_g90'] & ~D['on_gall'] & ~D['on_sun'] & ~D['on_clu'], 'gann 90 + confirmation': D['on_g90'] & D['conf'], 'gann any + confirmation': D['on_gall'] & D['conf'],
            'gann cluster + confirmation': D['on_clu'] & D['conf'], 'gann sun + confirmation': D['on_sun'] & D['conf'], 'gann sq9 + confirmation': D['sq'] & D['conf']}
    print('script-days', len(D['d']), 'expiry week', week.sum(), 'with a real current-month straddle', (week & D['real']).sum())
    print('\n== next day: heavy move (1.75x of its 20-day average) / gap / moved more than the IV assumed, 2019-21 | 2022-24 | 2025-26')
    for name, m in sets.items():
        print('%-32s' % name, *('  ' + rate(D, m & quiet, k) for k in ('heavy', 'gapy', 'over')))
    for title, part, ks in (('EXPIRY WEEK (1-4 days left)', week, ('o1', 'c1', 'mix')), ('OTHER DAYS (5+ left)', ~week, ('o1', 'c1', 'c2', 'c3'))):
        print('\n== %s: straddle bought at the close, %% of premium. o1 = sold at the next open, c1 c2 c3 = close after 1 2 3 days, mix = open if +20%% else close' % title)
        for name, m in sets.items():
            for k in ks:
                print('%-32s %-3s' % (name, k), stat(D, m & quiet & part, k))
    print('\n== expiry week by days left, and only real straddle prices')
    for x in (1, 2, 3, 4):
        for k in ('o1', 'c1'):
            print('left %d all  %s' % (x, k), stat(D, quiet & (D['left'] == x), k))
            print('left %d real %s' % (x, k), stat(D, quiet & (D['left'] == x) & D['real'], k))
    print('\n== expiry week, cheap options (IV assumes less than the real movement) with the other factors')
    fac = {'alone': quiet, 'cycle any z2': np.maximum.reduce([D['z1'], D['z3'], D['zl'], D['zy']]) >= 2, 'cycle any z3': sets['cycle: any z3'], 'gann 90 / cluster / any': D['g90'] | D['clu'] | D['gall'],
           'confirmation': D['conf'], 'gann + confirmation': D['conf'] & (D['on_g90'] | D['on_clu'] | D['on_gall']), 'moved 1.5x': D['today'] >= 1.5, 'IV down 8%': D['ivup'] <= -8, 'result in 4-10 days': (D['res'] > 3) & (D['res'] <= 10)}
    days = {'left 1,3,4': week & (D['left'] != 2), 'left 1': D['left'] == 1, 'left 2': D['left'] == 2, 'left 3': D['left'] == 3, 'left 4': D['left'] == 4, 'left 3-4 real': (D['left'] >= 3) & week & D['real'], 'left 5-7': (D['left'] >= 5) & (D['left'] <= 7)}
    both = D['real'] & D['real1']
    for lim in (9, 1.0, .9, .8):
        for lab, dm in {'left 4': D['left'] == 4, 'left 3': D['left'] == 3, 'left 2': D['left'] == 2, 'left 3-4': week & (D['left'] >= 3)}.items():
            print('buy and sell price real: r <= %.1f %-9s c1' % (lim, lab), stat(D, quiet & dm & both & (D['r'] <= lim), 'c1'))
            print('                         r2 <= %.1f %-8s c1' % (lim, lab), stat(D, quiet & dm & both & (D['r2'] <= lim), 'c1'))
    for lab, dm in {'left 4': D['left'] == 4, 'left 3-4': week & (D['left'] >= 3), 'left 1': D['left'] == 1}.items():
        for lim in (1.0, .9):
            for cut in (-5, -8, -15):
                print('%-9s r <= %.1f, IV %d%% c1   ' % (lab, lim, cut), stat(D, quiet & dm & (D['r'] <= lim) & (D['ivup'] <= cut), 'c1'))
    print('\n== at most 2 a day, cheapest first')
    for name, m, k in (('left 4, r <= 0.9', (D['left'] == 4) & (D['r'] <= .9), 'c1'), ('left 4, r <= 1.0', (D['left'] == 4) & (D['r'] <= 1), 'c1'), ('left 4, r <= 1.0, IV -8', (D['left'] == 4) & (D['r'] <= 1) & (D['ivup'] <= -8), 'c1'),
                       ('left 3-4, r <= 1.0, IV -8', week & (D['left'] >= 3) & (D['r'] <= 1) & (D['ivup'] <= -8), 'c1'), ('left 1, r <= 0.9', (D['left'] == 1) & (D['r'] <= .9), 'c1'), ('left 1, r <= 1.0', (D['left'] == 1) & (D['r'] <= 1), 'c1'),
                       ('cycle z2, r <= 1, expiry week', fac['cycle any z2'] & week & (D['left'] != 2) & (D['r'] <= 1), 'c1'), ('cycle z2, r <= 1, other', fac['cycle any z2'] & ~week & (D['r'] <= 1), 'c1'),
                       ('gann+conf, r <= 1, expiry week', fac['gann + confirmation'] & week & (D['left'] != 2) & (D['r'] <= 1), 'c1'), ('gann+conf, r <= 1, other', fac['gann + confirmation'] & ~week & (D['r'] <= 1), 'c2')):
        for top in (2, 5):
            print('%-32s top %d %s' % (name, top, k), stat(D, best(D, quiet & m, top), k))
    print('\n== other days (5+ left), cheap options with the other factors')
    for lim in (1.0, .9, .8):
        for name, m in fac.items():
            for k in ('c1', 'c2', 'c3'):
                print('r <= %.1f %-24s %s' % (lim, name, k), stat(D, quiet & ~week & (D['r'] <= lim) & m, k))
    print('\n== result tonight or tomorrow')
    for lab, part in (('expiry week', week), ('other days', ~week)):
        for x in (0, 1):
            for k in ('o1', 'c1'):
                print('%-12s result in %d days %s' % (lab, x, k), stat(D, part & (D['res'] == x), k))


if __name__ == '__main__':
    main()
