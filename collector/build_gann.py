"""W.D. Gann page (docs/gann.html): price levels and coming dates of every script, from its daily candles.

Levels for the next trading day, from the last big top and bottom (highest / lowest of 60 trading days on both sides):
  S  Square of 9   the root of the top / bottom price, moved by whole steps (90 degrees = 0.5). The step is the smallest of
                   45, 90, 180, 360 ... degrees that keeps two levels 1.5 usual days apart, so that a high-priced script
                   does not get a level every few points.
  R  range         1/8 parts and 1/3 parts between the top and the bottom, and 1.25, 1.5, 2 times the range beyond them
  A  angle         1x1, 1x2, 2x1 from the top (down) and the bottom (up). 1x1 = a tenth of the usual daily movement at that
                   top / bottom per trading day, because one rupee a day cannot fit every price
  O  old price     the last two big and the last small (20 days) tops and bottoms
Levels closer than 0.3 of a usual day are one zone; its strength is the number of different methods in it (1 to 4).
Dates: calendar days since the big tops / bottoms (cycles.py), and two or more counts together from the small ones.

Tested by tools/backtest_gann.py with this same code: price turned at these zones as often as at levels moved at random
(TEST below). They are for looking, not a signal.

The result goes into time_cycle.json of the private bucket 'owner' (key "gann"), which the admin and the members with the
"Time Cycle" right can already read, so this page needs no new storage rule. build_timecycle.py keeps the key.
"""
import datetime as dt, json, os, sys

import numpy as np

from build_analytics import load_px, split_adjust
from cycles import COUNTS, MAIN, pivots

BIG, SMALL = 60, 20
ATR = 20
NEAR = 0.3            # levels this close (in usual days) are one zone
REACH = 8             # zones this far (in usual days) from the price are kept
STEPS = [0.25 * 2 ** k for k in range(8)]
PARTS = [(1 / 8, '1/8'), (1 / 4, '1/4'), (1 / 3, '1/3'), (3 / 8, '3/8'), (1 / 2, '1/2'), (5 / 8, '5/8'), (2 / 3, '2/3'), (3 / 4, '3/4'), (7 / 8, '7/8')]
BEYOND = [(1.25, '1.25'), (1.5, '1.5'), (2, '2')]
ANGLES = [(0.5, '1x2'), (1, '1x1'), (2, '2x1')]
UNIT = 0.1            # 1x1 = this part of a usual day per trading day
AHEAD = 45            # calendar days of coming dates
JUMP = 0.08           # an opening gap this big on an ex-date (demerger, small bonus) is not a move of the market


def clean(rows, ex=()):
    """[date, o, h, l, c] in today's shares: split / bonus by build_analytics, demergers by the ex-date list"""
    out, f = [], 1.0
    rows = [r for r in split_adjust(rows) if r[4]]
    for i in range(len(rows) - 1, -1, -1):
        d, o, h, l, c = rows[i][:5]
        o, h, l = o or c, max(h or c, c), min(l or c, c)
        out.append([d, o * f, h * f, l * f, c * f])
        if i and d in ex and abs(o / rows[i - 1][4] - 1) > JUMP:
            f *= o / rows[i - 1][4]
    return out[::-1]


def usual(h, l, c):
    """usual daily movement in rupees at every candle: mean true range of 20 days"""
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, pc) - np.minimum(l, pc)
    k = np.cumsum(np.r_[0, tr])
    n = np.arange(1, len(c) + 1)
    lo = np.maximum(n - ATR, 0)
    return (k[n] - k[lo]) / (n - lo)


class Script:
    """candles with their tops and bottoms; at(i) uses only what was known after candle i"""

    def __init__(self, rows):
        self.d = [r[0] for r in rows]
        self.o, self.h, self.l, self.c = (np.array([r[k] for r in rows], float) for k in (1, 2, 3, 4))
        self.a = usual(self.h, self.l, self.c)
        self.piv = {}
        for w in (BIG, SMALL):
            top, bot = [], []
            for i, known in pivots(self.h, self.l, w):
                if self.h[i] == self.h[i - w:i + w + 1].max():
                    top.append(i)
                if self.l[i] == self.l[i - w:i + w + 1].min():
                    bot.append(i)
            self.piv[w] = (np.array(top, int), np.array(bot, int))

    def last(self, i, w, side, k=0):
        """candle of the k-th last top (side 0) / bottom (side 1) known after candle i, or None"""
        p = self.piv[w][side]
        n = int(np.searchsorted(p + w, i, 'right')) - 1 - k
        return int(p[n]) if n >= 0 else None

    def raw(self, i):
        """[(price, method, detail, from)] for the trading day after candle i. from = T / B (big), t / b (small), 2 = the one before"""
        a, price, out = self.a[i], self.c[i], []
        t, b = self.last(i, BIG, 0), self.last(i, BIG, 1)
        lo, hi = price - REACH * a, price + REACH * a
        if lo <= 0:
            lo = price * 0.05
        for p, who, base in ((t, 'T', self.h), (b, 'B', self.l)):
            if p is None:
                continue
            root = base[p] ** 0.5
            s = next((s for s in STEPS if 2 * price ** 0.5 * s >= 1.5 * a), STEPS[-1])
            for k in range(int(np.ceil((lo ** 0.5 - root) / s)), int(np.floor((hi ** 0.5 - root) / s)) + 1):
                if k and root + s * k > 0:
                    out.append(((root + s * k) ** 2, 'S', '%d' % round(abs(k) * s * 180), who))
            sign, n, unit = (-1 if who == 'T' else 1), i + 1 - p, UNIT * self.a[p]
            out += [(base[p] + sign * n * unit * x, 'A', name, who) for x, name in ANGLES]
        if t is not None and b is not None and self.h[t] > self.l[b]:
            H, W = self.h[t], self.h[t] - self.l[b]
            out += [(H - W + W * x, 'R', name, '') for x, name in PARTS]
            out += [(H - W + W * x, 'R', name, 'B') for x, name in BEYOND] + [(H - W * x, 'R', name, 'T') for x, name in BEYOND]
        for w, k, names in ((BIG, 0, 'TB'), (BIG, 1, 'TB'), (SMALL, 0, 'tb')):
            for side, base in ((0, self.h), (1, self.l)):
                p = self.last(i, w, side, k)
                if p is not None and not (w == SMALL and p == self.last(i, BIG, side)):
                    out.append((base[p], 'O', self.d[p], names[side]))
        return [x for x in out if lo <= x[0] <= hi]

    def zones(self, i):
        """[(price, strength, [levels])] lowest first"""
        out, group = [], []
        for x in sorted(self.raw(i)):
            if group and x[0] - group[0][0] > NEAR * self.a[i]:
                out.append(group)
                group = []
            group.append(x)
        if group:
            out.append(group)
        return [(sum(x[0] for x in g) / len(g), len({x[1] for x in g}), g) for g in out]

    def line(self, i):
        """(1x1 price for the next day, 'T' or 'B') of the newest big top / bottom"""
        t, b = self.last(i, BIG, 0), self.last(i, BIG, 1)
        if t is None and b is None:
            return None
        who, p = ('T', t) if b is None or (t is not None and t > b) else ('B', b)
        base, sign = (self.h, -1) if who == 'T' else (self.l, 1)
        return base[p] + sign * (i + 1 - p) * UNIT * self.a[p], who

    def dates(self, today):
        """{date: [[days, T/B/t/b, date of the top / bottom], ...]} of the next AHEAD days"""
        out = {}
        for w, names, days in ((BIG, 'TB', sorted(set(COUNTS + MAIN))), (SMALL, 'tb', COUNTS)):
            found = {}
            for side in (0, 1):
                for p in self.piv[w][side]:
                    start = dt.date.fromisoformat(self.d[p])
                    for n in days:
                        d = start + dt.timedelta(days=n)
                        if today < d <= today + dt.timedelta(days=AHEAD):
                            found.setdefault(d.isoformat(), []).append([n, names[side], self.d[p]])
            big = {tuple(x[2:]) for v in out.values() for x in v}
            for d, v in found.items():
                if w == SMALL:
                    v = [x for x in v if (x[2],) not in big]      # a big top is also a small one
                if v and (w == BIG or len(v) + len(out.get(d, [])) >= 2):
                    out.setdefault(d, []).extend(v)
        return out


def build(px, breaks, off=()):
    ex = {}
    for s, d in breaks:
        ex.setdefault(s, set()).add(d)
    out, asof = {}, max(rows[-1][0] for rows in px.values())
    today = dt.date.fromisoformat(asof)

    def trade(d):
        d = dt.date.fromisoformat(d)
        while d.weekday() > 4 or d in off:
            d += dt.timedelta(days=1)
        return d.isoformat()
    r2 = lambda v: round(float(v), 2)
    for s, rows in sorted(px.items()):
        rows = clean(rows, ex.get(s, ()))
        if len(rows) < 2 * BIG + 30 or (today - dt.date.fromisoformat(rows[-1][0])).days > 7:
            continue
        x = Script(rows)
        i = len(rows) - 1
        piv = {}
        for w, names in ((BIG, 'TB'), (SMALL, 'tb')):
            for side, base in ((0, x.h), (1, x.l)):
                p = x.last(i, w, side)
                if p is not None:
                    piv[names[side]] = [x.d[p], r2(base[p]), r2(x.a[p])]
        line = x.line(i)
        if not line:
            continue
        out[s] = {'c': r2(x.c[i]), 'a': r2(x.a[i]), 'p': piv, 'l': [r2(line[0]), line[1]],
                  'z': [[r2(p), n, [list(g[1:]) for g in v]] for p, n, v in x.zones(i)],
                  'd': [[d, trade(d), v] for d, v in sorted(x.dates(today).items())]}
    return {'asof': asof, 'q': out}


def main():
    from build_timecycle import META, load_breaks
    from paper_calls import storage
    from strategy_calls import FIXED, holidays
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    try:
        off = set(holidays(now))
    except Exception as e:  # noqa: BLE001
        print('gann: holiday list not read', type(e).__name__)
        off = set()
    off |= {dt.date(y, m, d) for y in (now.year, now.year + 1) for m, d in FIXED}
    g = build(load_px(), load_breaks(), off)
    b = storage()
    if not b:
        print('gann: no Supabase secrets, skipped')
        return
    if not any(f['name'] == META for f in b.list()):
        print('gann: no Time Cycle file yet, skipped')
        return
    meta = json.loads(b.download(META))
    meta['gann'] = g
    blob = json.dumps(meta, separators=(',', ':')).encode()
    b.upload(META, blob, {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('gann: %d scripts, %s, %d KB' % (len(g['q']), g['asof'], len(blob) // 1024))


if __name__ == '__main__':
    sys.exit(main())
