"""The numbers of the Breakout Trap Check page, measured with the page's own rules (collector/build_trapcheck.py).

  python tools/backtest_trapcheck.py CASH_FOLDER FO_FOLDER        (needs pandas)
CASH_FOLDER: nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv, one file per day, any names
FO_FOLDER  : the daily F&O bhavcopy zips, each named YYYY-MM-DD; they give the F&O list of each day, so scripts that left
             F&O are counted too
The table is made on 2020-23. The check on 2024-26 shows if it still holds on days it has never seen.
"""
import glob
import io
import os
import sys
import zipfile
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'collector'))
import build_trapcheck as T  # noqa: E402
from build_timecycle import load_breaks  # noqa: E402

SPLIT = '2024'


def cash(p):
    d = pd.read_csv(p, skipinitialspace=True, low_memory=False)
    d.columns = d.columns.str.strip()
    d = d[d.SERIES.isin(['EQ', 'BE'])]
    return pd.DataFrame({'s': d.SYMBOL, 'd': pd.to_datetime(d.DATE1.str.strip(), format='%d-%b-%Y').dt.strftime('%Y-%m-%d'),
                         'o': d.OPEN_PRICE, 'h': d.HIGH_PRICE, 'l': d.LOW_PRICE, 'c': d.CLOSE_PRICE, 'v': d.TTL_TRD_QNTY})


def names(p):
    z = zipfile.ZipFile(p)
    d = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), low_memory=False)
    d.columns = d.columns.str.strip()
    s = d[d.FinInstrmTp == 'STF'].TckrSymb if 'TckrSymb' in d else d[d.INSTRUMENT == 'FUTSTK'].SYMBOL
    return os.path.basename(p)[:10], set(s)


def main(cash_dir, fo_dir):
    with Pool() as pool:
        fo = dict(pool.imap(names, sorted(glob.glob(os.path.join(fo_dir, '*'))), 20))
        x = pd.concat(pool.imap(cash, sorted(glob.glob(os.path.join(cash_dir, '*'))), 20))
    x = x[x.s.isin(set().union(*fo.values()))].sort_values('v').drop_duplicates(['s', 'd'], keep='last').sort_values(['s', 'd'])
    pos = {d: i for i, d in enumerate(sorted(x.d.unique()))}
    exd = {}
    for s, d in load_breaks():
        exd.setdefault(s, set()).add(d)
    ev, nx = [], []
    for s, g in x.groupby('s'):
        r = T.clean(g[['d', 'o', 'h', 'l', 'c', 'v']].values.tolist(), exd.get(s, ()))
        d = [k[0] for k in r]
        h, l, c = (np.array([k[j] for k in r], dtype=float) for j in (2, 3, 4))
        a, hi, lo = T.series(h, l, c)
        n = len(c)
        whole = lambda i, j: j < n and pos[d[j]] - pos[d[i]] == j - i          # no missing days in between
        for i, side, lev in T.breaks(c, hi, lo):
            for k in range(T.WAIT):                                            # asked again on each of the next days
                j = i + k
                if j >= n or (c[j] - lev) * side < 0:
                    break
                if whole(j, j + T.WAIT) and s in fo.get(d[j], ()):
                    ev.append((d[j], side, k, (c[j] - lev) * side / a[j], ((c[j + 1:j + 1 + T.WAIT] - lev) * side < 0).any()))
        nx += [(d[i], (h[i + 1] - c[i]) / a[i], (c[i] - l[i + 1]) / a[i]) for i in range(T.LOOK, n - 1)
               if whole(i, i + 1) and a[i] > 0 and s in fo.get(d[i], ())]
    ev = pd.DataFrame(ev, columns=['d', 'side', 'k', 'x', 'fail'])
    ev['b'] = np.searchsorted(T.EDGES, ev.x, side='right')
    ev['old'] = ev.d < SPLIT
    pd.set_option('display.width', 160)
    for side in (1, -1):
        q = ev[ev.side == side]
        t = q.groupby(['b', 'old']).fail.agg(['size', 'mean']).unstack()
        print('\n%s: size and fail rate; True = 2020-23, False = 2024-26' % ('UP' if side > 0 else 'DOWN'))
        print(t.round(3).to_string())
        print('FAIL[%d] =' % side, [int(round(100 * v)) for v in q[q.old].groupby('b').fail.mean()])
        print('2024-26 by days since the breakout (rows) and distance:')
        print(q[~q.old].groupby(['k', 'b']).fail.mean().unstack().round(2).to_string())
        f = q[q.k == 0]
        print('first day, all: ', (100 * f.groupby(f.d.str[:4]).fail.mean()).round(1).to_dict())
    nx = pd.DataFrame(nx, columns=['d', 'u', 'w'])
    old, new = nx[nx.d < SPLIT], nx[nx.d >= SPLIT]
    print('\nnext day, set on 2020-23: middle', old.u.median().round(2), old.w.median().round(2), ' 9 of 10', old.u.quantile(.9).round(2), old.w.quantile(.9).round(2))
    for name, q in (('2024-26', new), ('2026', new[new.d >= '2026'])):
        u, w = q.u <= T.WIDE[0], q.w <= T.WIDE[1]
        print(name, len(q), 'high inside %.3f, low inside %.3f, both %.3f' % (u.mean(), w.mean(), (u & w).mean()))


if __name__ == '__main__':
    main(*sys.argv[1:3])
