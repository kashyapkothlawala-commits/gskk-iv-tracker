"""Did an IV week that went the same way in most past years do it again the next year? (IV Cycle on docs/ganndates.html)

  python tools/backtest_ivcycle.py <folder with the yearly csv.gz files of build_history.py>
For every F&O script of today and every calendar date: the IV change of the 7 days from that date (the same expiry on both days,
collector/build_ivcycle.py) in up to 15 earlier years, at least 8 of them, against the same dates one year later.
"""
import datetime as dt
import glob
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import build_history as H  # noqa: E402
import build_ivcycle as C  # noqa: E402


def read(folder):
    rows = [r for f in sorted(glob.glob(os.path.join(folder, '*.csv.gz'))) for r in H.read_raw(open(f, 'rb').read())]
    name, by = H.join_names(rows, H.renames()), defaultdict(list)
    for r in rows:
        by[name[r['s']]].append(r)
    end = max(r['d'] for r in rows)
    return {s: sorted(v, key=lambda r: r['d']) for s, v in by.items() if max(r['d'] for r in v) == end}


def table(job):
    """IV change of the 7 days from every date (rows) of every year (columns) for one script"""
    rows, cal, years, ex = job
    days = C.clean(rows, cal, ex)
    o = np.array([dt.date.fromisoformat(d).toordinal() for d, _ in days])
    m = np.full((365, len(years)), np.nan)
    for k, y in enumerate(years):
        for n in range(365):
            q = (dt.date(2023, 1, 1) + dt.timedelta(n)).replace(year=y).toordinal()
            i, j = np.searchsorted(o, q) - 1, np.searchsorted(o, q + 7) - 1
            if i >= 0 and j > i and q + 7 <= o[-1] + 1 and q - o[i] <= 6 and q + 7 - o[j] <= 6:
                c = C.change(days, i, j, cal)
                m[n, k] = np.nan if c is None else c
    return m


def main(folder):
    by = read(folder)
    cal, ex = C.calendar(by), H.ex_dates()
    years = list(range(H.FIRST + 1, int(max(cal)[:4]) + 1))
    with ProcessPoolExecutor() as pool:
        T = list(pool.map(table, [(v, cal, years, ex.get(s, ())) for s, v in by.items()], chunksize=8))
    for share in (0.7, 0.8, 0.9):
        for side, word in ((1, 'up'), (-1, 'down')):
            hit = n = base = nb = 0
            by, low = {}, []
            for k in range(8, len(years)):
                h1 = n1 = 0
                for m in T:
                    past, now = m[:, max(0, k - 15):k], m[:, k]
                    c, u = (~np.isnan(past)).sum(1), (side * past > 0).sum(1)
                    ok = ~np.isnan(now) & (c >= 8)
                    sel = ok & (u >= share * c - 1e-9)
                    h1, n1 = h1 + (side * now[sel] > 0).sum(), n1 + sel.sum()
                    base, nb = base + (side * now[ok] > 0).sum(), nb + ok.sum()
                hit, n = hit + h1, n + n1
                by[years[k]] = round(100 * h1 / max(n1, 1))
            print('%d%%+ %-4s cases %6d  next year the same %.1f%%  any week %.1f%%  by year %s' % (100 * share, word, n, 100 * hit / n, 100 * base / nb, by))


if __name__ == '__main__':
    main(sys.argv[1])
