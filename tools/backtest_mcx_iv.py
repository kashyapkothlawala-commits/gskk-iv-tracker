"""MCX IV Cycle (docs/mcx.html#iv): did a month in which the IV went the same way in most past years do it again the next year?

  python tools/backtest_mcx_iv.py <mcx_iv.json of collector/build_mcx_iv.py>
Every commodity, calendar month and 7-day week (starting on each day of the year): up to 15 earlier years, at least 8, against
the next year. Also prints the table of the page, to compare with it.
"""
import bisect
import datetime as dt
import json
import sys
from itertools import accumulate

import numpy as np

E = dt.date(1970, 1, 1).toordinal()


def change(o, v, a, b):
    if any((o[-1] + k - 1) % 7 < 5 for k in range(1, b - o[-1] + 1)):       # not over yet
        return None
    i, j = bisect.bisect_left(o, a) - 1, bisect.bisect_left(o, b + 1) - 1
    return 100 * (v[j] / v[i] - 1) if i >= 0 and j > i and a - o[i] <= 6 and b + 1 - o[j] <= 6 else None


def windows(kind):
    if kind == 'month':
        return [lambda y, m=m: (dt.date(y, m, 1).toordinal(), (dt.date(y + m // 12, m % 12 + 1, 1)).toordinal() - 1) for m in range(1, 13)]
    days = [dt.date(2023, 1, 1) + dt.timedelta(n) for n in range(365)]
    return [lambda y, d=d: (d.replace(year=y).toordinal(), d.replace(year=y).toordinal() + 6) for d in days]


def main(path):
    S = json.load(open(path))['s']
    T = {n: ([d + E for d in accumulate(s['d'])], s['x'], s['kind']) for n, s in S.items()}
    for n, (o, v, kind) in T.items():
        row = []
        for w in windows('month'):
            c = [x for x in (change(o, v, *w(y)) for y in range(dt.date.fromordinal(o[-1]).year, 2005, -1)) if x is not None][:15]
            row.append('%+.1f %d/%d' % (np.median(c), sum(x > 0 for x in c), len(c)))
        print(n, kind, dt.date.fromordinal(o[0]), dt.date.fromordinal(o[-1]), ' | '.join(row))
    for kind in ('iv', 'hv'):
        for win in ('month', 'week'):
            for side, word in ((1, 'up'), (-1, 'down')):
                hit = n = base = nb = 0
                for o, v, k in T.values():
                    if k != kind:
                        continue
                    for w in windows(win):
                        c = [(y, change(o, v, *w(y))) for y in range(2007, dt.date.fromordinal(o[-1]).year + 1)]
                        c = [(y, x) for y, x in c if x is not None]
                        for q in range(8, len(c)):
                            past, now = [x for _, x in c[max(0, q - 15):q]], side * c[q][1] > 0
                            base, nb = base + now, nb + 1
                            if sum(side * x > 0 for x in past) >= 0.7 * len(past) - 1e-9:
                                hit, n = hit + now, n + 1
                print('%s %-5s 70%%+ %-4s cases %5d  next year the same %.1f%%  any %.1f%%' % (kind, win, word, n, 100 * hit / max(n, 1), 100 * base / nb))


if __name__ == '__main__':
    main(sys.argv[1])
