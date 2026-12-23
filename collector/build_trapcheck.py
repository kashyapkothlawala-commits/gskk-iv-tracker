"""Breakout Trap Check page (docs/trapcheck.html): how often a breakout like today's fell back, and tomorrow's usual range.

A breakout  = a close above the high (below the low) of the 20 trading days before it, when the day before was not one.
A trap      = within the next 5 trading days a close comes back inside that level.
The only thing that told traps apart in our test is how far the close is beyond the level, in units of the script's own
average daily range (ATR, 14 days). Volume, delivery and OI added almost nothing, so they are not used. The page gives
no buy or sell signal, because none made money after costs. Numbers: tools/backtest_trapcheck.py, NSE files, the F&O list
of each day; limits set on 2020-23 and checked on 2024-26.

Runs in the daily run and after a change (Build Trap Check). The result goes into time_cycle.json of the private bucket
'owner' under the key "trap": the page has the same right as Time Cycle, so no new Supabase setup is needed.
"""
import datetime as dt
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import load_px, load_results, split_adjust  # noqa: E402

LOOK, ATR, WAIT = 20, 14, 5
INDEXES = ('NIFTY', 'BANKNIFTY')
GAP = 0.08                               # a bigger gap on an ex-date is not a move of the market
# distance beyond the level in ATR -> % that closed back inside within 5 trading days, for (up, down) breaks
EDGES = [0.25, 0.5, 1, 1.5, 2.5]
FAIL = {1: [68, 55, 41, 24, 11, 3], -1: [71, 62, 44, 28, 15, 3]}
# next day's high and low from the close, in ATR: middle value, and the limit held on 9 of 10 days on each side
MID, WIDE = (0.44, 0.35), (1.16, 1.06)


def clean(rows, ex):
    """candles in today's shares; ex = ex-dates of this script (demergers and rights are not usual split ratios)"""
    rows, out, f = split_adjust(rows), [], 1.0
    for i in range(len(rows) - 1, -1, -1):
        d, o, h, l, c = rows[i][:5]
        o, h, l = o or c, max(h or c, c), min(l or c, c)
        out.append((d, o * f, h * f, l * f, c * f))
        if i and d in ex and abs(o / rows[i - 1][4] - 1) > GAP:
            f *= o / rows[i - 1][4]
    return out[::-1]


def series(h, l, c):
    """(ATR up to each day, high of the 20 days before, low of the 20 days before); nan where there are too few days"""
    n = len(c)
    a, hi, lo = (np.full(n, np.nan) for _ in range(3))
    if n <= LOOK:
        return a, hi, lo
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, pc) - np.minimum(l, pc)
    win = np.lib.stride_tricks.sliding_window_view
    a[ATR:] = win(tr[1:], ATR).mean(1)
    hi[LOOK:] = win(h, LOOK)[:-1].max(1)
    lo[LOOK:] = win(l, LOOK)[:-1].min(1)
    return a, hi, lo


def breaks(c, hi, lo):
    """[(day index, side, level)] of every fresh breakout"""
    out = []
    for side, lev in ((1, hi), (-1, lo)):
        out += [(int(i), side, float(lev[i])) for i in np.flatnonzero(fresh(c, lev, side))]
    return sorted(out)


def fresh(c, lev, side):
    b = (c - lev) * side > 0                       # nan compares as False
    b[1:] &= ~b[:-1]
    b[:LOOK + 1] = False
    return b


def bucket(dist):
    return int(np.searchsorted(EDGES, dist, side='right'))


def build(px, exd, results, today):
    asof = max(r[-1][0] for r in px.values())
    out = {}
    for s, rows in sorted(px.items()):
        if s in INDEXES or rows[-1][0] != asof:       # tested on stocks only; an old price gives a wrong answer
            continue
        x = clean(rows, exd.get(s, ()))
        if len(x) < LOOK + ATR:
            continue
        h, l, c = (np.array([r[k] for r in x], dtype=float) for k in (2, 3, 4))
        a, hi, lo = series(h, l, c)
        n = len(x) - 1
        if not a[n] > 0:
            continue
        o = {'c': round(float(c[n]), 2), 'a': round(float(a[n]), 2)}
        last = [b for b in breaks(c, hi, lo) if n - b[0] < WAIT]
        if last:
            i, side, lev = last[-1]
            back = [j for j in range(i + 1, n + 1) if (c[j] - lev) * side < 0]
            b = {'d': x[i][0], 'n': side, 'l': round(lev, 2), 'k': n - i}
            if back:
                b['f'] = x[back[0]][0]                                # closed back inside: a trap
            else:
                b['p'] = FAIL[side][bucket((c[n] - lev) * side / a[n])]
            o['b'] = b
        nxt = [d for d, _ in results.get(s, []) if d > dt.date.fromisoformat(asof)]
        if nxt and (nxt[0] - today).days <= 7:
            o['r'] = nxt[0].isoformat()
        out[s] = o
    return {'asof': asof, 'mid': MID, 'wide': WIDE, 'q': out}


def main():
    from build_timecycle import META, load_breaks
    from paper_calls import storage
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    exd = {}
    for s, d in load_breaks():
        exd.setdefault(s, set()).add(d)
    t = build(load_px(), exd, load_results(today), today)
    b = storage()
    if not b:
        print('trap check: no Supabase secrets, skipped')
        return
    if not any(f['name'] == META for f in b.list()):
        print('trap check: no Time Cycle file yet, skipped')
        return
    meta = json.loads(b.download(META))
    meta['trap'] = t
    blob = json.dumps(meta, separators=(',', ':')).encode()
    b.upload(META, blob, {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('trap check: %d scripts, %d breakouts, %s, %d KB' % (
        len(t['q']), sum('b' in v for v in t['q'].values()), t['asof'], len(blob) // 1024))


if __name__ == '__main__':
    sys.exit(main())
