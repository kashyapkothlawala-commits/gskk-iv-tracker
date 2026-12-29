"""Did an IV week that went the same way in most past years do it again the next year? (IV Cycle on docs/ganndates.html)

  python tools/backtest_ivcycle.py <folder with the yearly csv.gz files of build_history.py>
For every F&O script of today and every calendar date: the IV change of the 7 days from that date (one expiry held,
collector/build_ivcycle.py) in up to 15 earlier years, at least 8 of them, against the same dates one year later.
"""
import datetime as dt
import glob
import os
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import build_history as H  # noqa: E402
import build_ivcycle as C  # noqa: E402


def read(folder):
    rows = [r for f in sorted(glob.glob(os.path.join(folder, '*.csv.gz'))) for r in H.read_raw(open(f, 'rb').read())]
    name, by, tdays, ex = H.join_names(rows, H.renames()), defaultdict(list), sorted({r['d'] for r in rows}), H.ex_dates()
    for r in rows:
        by[name[r['s']]].append(r)
    return {s: H.series(sorted(v, key=lambda r: r['d']), tdays, ex.get(s, ())) for s, v in by.items()}


def chain(days, after):
    """day numbers, IV index, part (nothing is compared between two parts)"""
    P, last, part, out = 1.0, None, 0, []
    for x, h, o in zip(days, *C.hold(days, after)):
        if o:
            P *= o / last
        elif h and last:
            part += 1
        last = h or o or last
        out.append((dt.date.fromisoformat(x[0]).toordinal(), P if h or o else np.nan, part))
    return np.array(out)


def main(folder):
    data = read(folder)
    end = max(v[-1][0] for v in data.values())
    exp = sorted({x[13] for v in data.values() for x in v if x[13]})
    after, years = dict(zip(exp, exp[1:])), range(H.FIRST + 1, int(end[:4]) + 1)
    T = []
    for s, v in data.items():
        if v[-1][0] != end:
            continue
        a = chain(v, after)
        m = np.full((365, len(years)), np.nan)
        for k, y in enumerate(years):
            q = np.array([dt.date(y, 1, 1).toordinal() + i for i in range(365)])
            i, j = np.searchsorted(a[:, 0], q) - 1, np.searchsorted(a[:, 0], q + 7) - 1
            ok = (i >= 0) & (j > i) & (q + 7 <= a[-1, 0] + 1)
            ok &= (q - a[i, 0] <= 6) & (q + 7 - a[j, 0] <= 6) & (a[i, 2] == a[j, 2])
            m[ok, k] = 100 * (a[j, 1] / a[i, 1] - 1)[ok]
        T.append(m)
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
