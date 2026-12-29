"""Past-data test and training of the Long-Short Trial model (collector/long_short.py), from NSE's daily files since 2002.

  python tools/backtest_longshort.py FOLDER          test on every year from 2006, each with a model of earlier years only
  python tools/backtest_longshort.py FOLDER --save   also make the model of the trial from all years (long_short_model.npz)
FOLDER/fo and FOLDER/cm hold the daily zip files named YYYY-MM-DD.zip. Needs pandas and scikit-learn.
The stocks are the ones that had a future on that day, so companies that later left F&O are in the test.
"""
import glob, os, sys
from multiprocessing import Pool

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import long_short as ls  # noqa: E402

H, FIRST = ls.HOLD, 2006
# demergers, and splits that the old files show without a new lot size (stock + month); later ones are in price_breaks.csv
JUMPS = set('''ABFRL2025-05 ABIRLANUVO2016-01 ADANIENT2015-06 ADANIENT2018-09 AREVAT&D2011-12 ARVIND2018-11 CENTURYTEX2019-10 CESC2018-10
CROMPGREAV2016-03 IBREALEST2011-12 IDFC2015-09 IDFC2015-10 KPIT2019-01 LT2013-07 NMDC2022-10 PEL2022-08 RELIANCE2006-01 ROLTA2008-01 SIEMENS2025-04
SINTEX2017-05 TATACHEM2020-03 TATAMOTORS2025-10 TRIVENI2011-05 VEDL2026-04 VSNL2002-01'''.split())


def read(p):
    day = os.path.basename(p)[:10]
    out = p[:-4] + '.pkl'
    if not os.path.exists(out):
        b = open(p, 'rb').read()
        try:
            pd.to_pickle(ls.futures(b, day) if '/fo/' in p else ls.shares(b, day), out)
        except (KeyError, ValueError, AttributeError) as e:
            print('left out', day, type(e).__name__)
            return None
    return pd.read_pickle(out)


def load(folder):
    with Pool(4) as P:
        x = pd.concat([d for d in P.imap(read, sorted(glob.glob(folder + '/fo/*.zip')), 20) if d is not None], ignore_index=True)
        syms = set(x.sym)
        cm = pd.concat([d[d.sym.isin(syms)] for d in P.imap(read, sorted(glob.glob(folder + '/cm/*.zip')), 20) if d is not None], ignore_index=True)
    cm = cm[cm.date.isin(x.date.unique())]
    x.loc[(x.sym == 'YESBANK') & (x.date.dt.year == 2020), 'lot'] = np.nan       # lots worked out from tiny prices are not exact
    return x, cm


def setup(folder):
    global S, X, mask, fut, days, yr
    x, cm = load(folder)
    days = pd.DatetimeIndex(sorted(x.date.unique()))
    br = ls.load_breaks() | {(k[:-7], str(d.date())) for k in JUMPS for d in days[days.strftime('%Y-%m') == k[-7:]]}
    S = ls.signals(x, cm, br, ls.load_sectors())
    X, mask, yr = S['X'], S['trade'].values, days.year.values
    T, N = mask.shape
    roo = S['roo'].values
    c = np.vstack([np.zeros((1, N)), np.cumsum(np.log1p(np.nan_to_num(np.clip(roo, -.6, 1.5))), 0)])
    f = np.full((T, N), np.nan)                       # in at the next open, out 5 openings later
    m = T - 1 - H
    f[:m] = c[1 + H:1 + H + m] - c[1:1 + m]
    f[:m][np.isnan(roo[1:1 + m])] = np.nan
    f[~mask] = np.nan
    fut = pd.DataFrame(f).rank(axis=1, pct=True).values - .5


def train(end):
    """a model of the days before index `end`, whose 5-day results were known by then"""
    t = np.zeros(mask.shape, bool)
    t[250:end - H - 2:2] = True
    t &= np.isfinite(fut)
    return HistGradientBoostingRegressor(max_iter=120, learning_rate=.04, max_leaf_nodes=12, min_samples_leaf=1500, l2_regularization=20,
                                         max_features=.4, random_state=0).fit(X[t], fut[t])


def year(y):
    a, b = np.searchsorted(yr, y), np.searchsorted(yr, y, 'right')
    te = np.zeros(mask.shape, bool)
    te[a:b] = mask[a:b]
    m = train(a)
    return te, m.predict(X[te])


def result(score, start):
    """daily profit and turnover of 100 long / 100 short, names changed every 5 days"""
    n, T = ls.SIDE, len(days)
    W, now = np.zeros(mask.shape), np.zeros(mask.shape[1])
    beta = S['beta'].fillna(1).values
    for i in range(T):
        if i % H == start:
            now = np.zeros(mask.shape[1])
            q = np.flatnonzero(np.isfinite(score[i]))
            if len(q) >= 4 * n:
                q = q[np.argsort(score[i][q], kind='stable')]
                wl, ws = ls.balance(beta[i][q[-n:]].mean(), beta[i][q[:n]].mean())
                now[q[-n:]], now[q[:n]] = wl / n, -ws / n
        W[i] = now
    e = S['exp']
    roll = ((e != e.shift(1)) & e.notna() & e.shift(1).notna()).values
    roo = S['roo'].values
    w = np.vstack([np.zeros((1, W.shape[1])), W[:-1]]) * np.isfinite(roo)
    was = np.vstack([np.zeros((1, W.shape[1])), w[:-1]])
    return (w * np.nan_to_num(roo)).sum(1), np.abs(w - was).sum(1) + 2 * (np.minimum(np.abs(w), np.abs(was)) * roll).sum(1)


if __name__ == '__main__':
    setup(sys.argv[1])
    with Pool(4) as P:
        got = P.map(year, range(FIRST, yr[-1] + 1), 1)
    score = np.full(mask.shape, np.nan)
    for te, p in got:
        score[te] = p
    R = [result(score, s) for s in range(H)]
    net = np.mean([g - t * ls.COST for g, t in R], 0)
    print('% a year after costs, mean of the 5 possible starting days')
    out = {}
    for a, b in ((2006, 2010), (2011, 2015), (2016, 2019), (2020, 2023), (2024, 2026), (2020, 2026)):
        k = (yr >= a) & (yr <= b)
        out['%d-%02d' % (a, b % 100)] = round(net[k].mean() * 25000)
    print(out, 'by year', {int(y): round(net[yr == y].sum() * 100) for y in range(FIRST, yr[-1] + 1)})
    k = yr >= 2020
    w = np.concatenate([pd.Series((g - t * ls.COST)[k]).rolling(65).sum().dropna().values for g, t in R]) * 100
    print('65 trading days, 2020 on: middle %.1f, lowest 10%% %.1f, highest 10%% %.1f, above zero %.0f%%' % (*np.percentile(w, [50, 10, 90]), 100 * (w > 0).mean()))
    if '--save' in sys.argv:
        m = train(len(days))
        ls.save_model(m, S['names'])
        q = X[-1][mask[-1]]
        print('model saved, %d KB, differs from scikit-learn by %.1e' % (os.path.getsize(ls.MODEL) // 1024, np.abs(m.predict(q) - ls.predict(q, S['names'])).max()))
