"""Do the dates of the MCX page (collector/build_mcx.py) mean anything? US futures since 2000, every date from older candles only.

  python tools/backtest_mcx.py      prints counts and % only, no price

1 Gann: on a Gann date, is there a turn (highest / lowest of 5 or 10 days on both sides) within a day, or a big day (range
  1.75x usual), more often than on all days?
2 Time cycle: a period of 5 days that moved 3 %+ in half or more of the earlier years (8+): how often does it again the next year?
3 Seasonal weeks: a week that closed in one direction in 70 %+ of the last 15 years: the same again the next year?
4 Contract change: is the opening gap larger on the days rolls() names?
"""
import datetime as dt, os, sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import build_mcx as M  # noqa: E402

FROM = '2004'


def gann_test(name, rows, tot):
    days = [r[0] for r in rows]
    n, pos = len(days), {d: i for i, d in enumerate(days)}
    h, l, c = (np.array([r[k] for r in rows]) for k in (2, 3, 4))
    tn = M.turns(rows)
    due = np.zeros(n, bool)
    start, end = dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1])
    # a small top is known 20 candles later and its first count is 30 days: a count that comes before it is known is dropped
    known = {w: {days[i]: days[min(i + w, n - 1)] for i, _ in tn[w]} for w in tn}
    for d, v in M.gann(days, tn, start, end).items():
        v = [x for x in v if known[M.BIG if x[1] in 'TB' else M.SMALL][x[2]] < d]
        if not (any(x[1] in 'TB' for x in v) or len(v) >= 2):
            continue
        d = dt.date.fromisoformat(d)
        while d <= end and d.isoformat() not in pos:
            d += dt.timedelta(days=1)
        if d <= end:
            due[pos[d.isoformat()]] = True
    tr = np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])
    use = np.array([d >= FROM for d in days])
    use[:70] = use[-12:] = False
    out = {}
    for w in (5, 10):
        t = np.zeros(n, bool)
        t[[i for i, _ in M.pivots(h, l, w)]] = True
        out['turn%d' % w] = t | np.roll(t, 1) | np.roll(t, -1)
    big = np.zeros(n, bool)
    for i in range(22, n):
        big[i] = tr[i - 1] >= 1.75 * tr[i - 21:i - 1].mean()
    out['big day'] = big
    for k, t in out.items():
        a, b = t[use & due], t[use]
        print('%-10s gann %-7s %4d dates %5.1f%%  all days %5.1f%%' % (name, k, len(a), 100 * a.mean(), 100 * b.mean()))
        tot.setdefault(k, []).append((a.sum(), len(a), b.mean() * len(a)))


def cycle_test(name, rows, tot):
    mv = M.moves(rows, M.rolls(name, [r[0] for r in rows]))
    P = np.cumprod([1] + [1 + m[1] / 100 for m in mv])
    ords = np.array([dt.date.fromisoformat(m[0]).toordinal() for m in mv])
    Y = range(int(mv[0][0][:4]) + 1, int(mv[-1][0][:4]) + 1)
    span = 5
    hits = {}
    for doy in range(0, 365, 5):
        for y in Y:
            a = (dt.date(y, 1, 1) + dt.timedelta(days=doy)).toordinal()
            i, j = np.searchsorted(ords, a), np.searchsorted(ords, a + span)
            if a + span <= ords[-1] and j > i:
                hits[doy, y] = abs(P[j] / P[i] - 1) >= 0.03
    again = usual = k = 0
    for (doy, y), hit in hits.items():
        old = [hits[doy, z] for z in Y if z < y and (doy, z) in hits]
        if len(old) >= 8 and np.mean(old) >= 0.5:
            same = [v for (d, z), v in hits.items() if z == y]
            again, usual, k = again + hit, usual + np.mean(same), k + 1
    print('%-10s cycle 3%%+ in half of the years: %d cases, again %.0f%%, other dates of that year %.0f%%' % (
        name, k, 100 * again / max(k, 1), 100 * usual / max(k, 1)))
    tot.setdefault('cycle', []).append((again, k, usual))


def week_test(name, rows, tot):
    """weeks picked like seasons() from the 15 years before: did the next year close in the same direction?"""
    mv = M.moves(rows, M.rolls(name, [r[0] for r in rows]))
    P = np.cumprod(np.r_[1, [1 + m[1] / 100 for m in mv]])
    ords = np.array([dt.date.fromisoformat(m[0]).toordinal() for m in mv])
    first, last = int(mv[0][0][:4]), int(mv[-1][0][:4])
    ok = usual = k = 0
    for doy in range(0, 364, 7):
        d = dt.date(2023, 1, 1) + dt.timedelta(days=doy)
        v = {y: M.week(ords, P, d, y) for y in range(first, last + 1)}
        for y in range(first + 8, last + 1):
            old = [v[z] for z in range(y - M.YEARS, y) if v.get(z) is not None]
            up, dn = sum(x > 0 for x in old), sum(x < 0 for x in old)
            if v[y] is None or len(old) < 8 or max(up, dn) < M.SAME * len(old):
                continue
            i = np.searchsorted(ords, dt.date(y, 1, 1).toordinal())
            base = np.mean(P[i + 5:i + 255] > P[i:i + 250][:len(P[i + 5:i + 255])])
            ok, usual, k = ok + (v[y] > 0 if up > dn else v[y] < 0), usual + (base if up > dn else 1 - base), k + 1
    print('%-10s week in the same direction 70%%+: %d cases, again %.0f%%, any week of that year %.0f%%' % (name, k, 100 * ok / max(k, 1), 100 * usual / max(k, 1)))
    tot.setdefault('week', []).append((ok, k, usual))


def main():
    tot = {}
    for name, ticker in M.US.items():
        rows = M.candles(ticker)
        days = [r[0] for r in rows]
        gap = {rows[i][0]: abs(rows[i][1] / rows[i - 1][4] - 1) for i in range(1, len(rows)) if rows[i - 1][4] > 0}
        r = M.rolls(name, days)
        print('%-10s %d candles %s to %s; middle gap at the open %.2f%%, on contract changes %.2f%% (%d days); long holes %s' % (
            name, len(rows), days[0], days[-1], 100 * np.median(list(gap.values())),
            100 * np.median([gap[d] for d in r if d in gap] or [0]), len(r),
            [(a, b) for a, b in zip(days, days[1:]) if (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days > 6][:6]))
        by = {}
        for i in range(1, len(rows)):        # which trading day of the month (from its end) has the large gaps
            left = sum(d[:7] == days[i][:7] for d in days[i:i + 25])
            by.setdefault(left, []).append(gap.get(days[i], 0))
        print('   gap by trading days left in the month:', ' '.join('%d:%.2f' % (k, 100 * np.median(v)) for k, v in sorted(by.items()) if len(v) > 50))
        gann_test(name, rows, tot)
        cycle_test(name, rows, tot)
        week_test(name, rows, tot)
    for k, v in tot.items():
        a, n, b = (sum(x[i] for x in v) for i in range(3))
        p = b / n
        print('ALL %-8s %d cases: %.1f%%, usual %.1f%%, error %.1f' % (k, n, 100 * a / n, 100 * p, 100 * (p * (1 - p) / n) ** .5))


if __name__ == '__main__':
    main()
