"""Backtest behind the "Today's plan" page (build_plan.py), on REAL option prices from the NSE F&O bhavcopy.

  python collector/backtest_plan.py [folder]      (needs pandas; the first run downloads about 1,230 files, 5-10 minutes)

Every trading day since January 2022, for every F&O stock: the straddle nearest to the money whose call and put both
traded, bought at the close and valued at the close 1-5 trading days later at the same strike and expiry. A leg that did
not trade that day is taken from the other leg and the future (put-call parity). Stocks with a result in the next
11 trading days are left out of everything except the result test. The numbers are the BUYER's result in % of the
premium, before brokerage, taxes and bid-ask; the seller gets the opposite. Days overlap, so they are not independent.
The limits were chosen on all years together; the two columns only show that they held in both halves.
The printed table is copied to STATS in build_plan.py. Past results, not a prediction.
"""
import bisect
import datetime as dt
import glob
import io
import os
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import load_results  # noqa: E402
from build_plan import CHEAP, DEAR, FULL, MIN_LEFT, NEAR, RANGE, SELL, WEAK  # noqa: E402

DIR = sys.argv[1] if len(sys.argv) > 1 else '/tmp/bhavcopy'
BASE = 'https://nsearchives.nseindia.com/content/'
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
      'Referer': 'https://www.nseindia.com/'}
NEW = ['FinInstrmTp', 'TckrSymb', 'XpryDt', 'StrkPric', 'OptnTp', 'HghPric', 'LwPric', 'ClsPric', 'TtlTradgVol']
OLD = ['INSTRUMENT', 'SYMBOL', 'EXPIRY_DT', 'STRIKE_PR', 'OPTION_TYP', 'HIGH', 'LOW', 'CLOSE', 'CONTRACTS']
HOLD = (1, 2, 5)


def fetch(day):
    path = os.path.join(DIR, '%s.pkl' % day)
    if os.path.exists(path):
        return 'have'
    new = day.year >= 2024
    url = BASE + ('fo/BhavCopy_NSE_FO_0_0_0_%s_F_0000.csv.zip' % day.strftime('%Y%m%d') if new else
                  'historical/DERIVATIVES/%s/fo%sbhav.csv.zip' % (day.strftime('%Y/%b').upper(), day.strftime('%d%b%Y').upper()))
    for i in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=60)
            if r.status_code == 404:
                return 'holiday'
            z = zipfile.ZipFile(io.BytesIO(r.content))
            x = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)[NEW if new else OLD]
            x.columns = ['i', 's', 'e', 'k', 't', 'h', 'l', 'c', 'v']
            x = x[x.i.isin(['STF', 'STO', 'FUTSTK', 'OPTSTK'])]
            x['e'] = pd.to_datetime(x.e.astype(str).str.strip(), format='%Y-%m-%d' if new else '%d-%b-%Y')
            x['f'] = x.i.isin(['STF', 'FUTSTK'])
            fut = x[x.f].sort_values('e').groupby('s').c.first()
            x = x[(x.f | (x.v > 0) & ((x.k / x.s.map(fut) - 1).abs() < .25)) & ((x.e - pd.Timestamp(day)).dt.days <= 65)]
            x.drop(columns='i').to_pickle(path)
            return 'new'
        except Exception:  # noqa: BLE001
            time.sleep(3 * (i + 1))
    return 'failed'


def load(path):
    x = pd.read_pickle(path)
    return x[x.f].set_index(['s', 'e']), x[~x.f].pivot_table(index=['s', 'e', 'k'], columns='t', values='c', aggfunc='last')


def straddles(job):
    files, lo, hi = job
    day = {i: load(files[i]) for i in range(lo, min(len(files), hi + max(HOLD)))}
    out = []
    for i in range(lo, hi):
        fut, opt = day[i]
        d = pd.Timestamp(os.path.basename(files[i])[:-4])
        b = opt.dropna().reset_index().join(fut[['c', 'h', 'l']], on=['s', 'e']).dropna(subset=['c'])
        b['far'] = (b.k / b.c - 1).abs()
        b = b[b.far < .03].sort_values('far').groupby(['s', 'e']).head(1)
        b['d'], b['left'], b['st'] = d, (b.e - d).dt.days, b.CE + b.PE
        b = b[b.left >= 1]
        for n in HOLD:
            if i + n >= len(files):
                b['r%d' % n] = b['m%d' % n] = np.nan
                continue
            f2, o2 = day[i + n]
            q = o2.reindex(pd.MultiIndex.from_frame(b[['s', 'e', 'k']]))
            k, s2 = b.k.values, f2.c.reindex(pd.MultiIndex.from_frame(b[['s', 'e']])).values
            c, p = q.CE.values, q.PE.values
            c, p = np.where(np.isnan(c), p + s2 - k, c), np.where(np.isnan(p), c - s2 + k, p)
            move = 100 * (s2 / b.c.values - 1)
            ok = np.abs(move) < 30          # more is a split / bonus
            b['m%d' % n] = np.where(ok, move, np.nan)
            b['r%d' % n] = np.where(ok, 100 * (np.maximum(c + p, np.abs(s2 - k)) / b.st.values - 1), np.nan)
        out.append(b)
    return pd.concat(out)


def show(name, x, col):
    a = [v[col].dropna() for v in (x[x.d < '2025'], x[x.d >= '2025'])]
    print('%-26s' % name, ' | '.join('n %6d  buyer won %4.1f%%  avg %5.1f  1 in 20 above %5.1f' % (
        len(v), 100 * (v > 0).mean(), v.mean(), v.quantile(.95)) for v in a))


def main():
    os.makedirs(DIR, exist_ok=True)
    end = dt.date.today()
    want = [dt.date(2022, 1, 3) + dt.timedelta(days=i) for i in range((end - dt.date(2022, 1, 3)).days + 1)]
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(fetch, [d for d in want if d.weekday() < 5]))
    files = sorted(glob.glob(os.path.join(DIR, '*.pkl')))
    print('files', len(files), 'failed', got.count('failed'))
    with Pool() as pool:
        x = pd.concat(pool.map(straddles, [(files, a, min(len(files), a + 40)) for a in range(0, len(files), 40)], chunksize=1))
    x['iv'] = 100 * x.st / (.798 * x.c * np.sqrt(x.left / 365))
    x = x[(x.iv > 8) & (x.iv < 200)]
    days = sorted(x.d.unique())
    pos = {d: i for i, d in enumerate(days)}
    res = {s: [pd.Timestamp(d) for d, _ in v] for s, v in load_results(end).items()}

    def ahead(s, d):
        a = res.get(s, [])
        i = bisect.bisect_left(a, d)
        return bisect.bisect_left(days, a[i]) - pos[d] if i < len(a) else 99
    x['nr'] = [ahead(s, d) for s, d in zip(x.s, x.d)]

    # movement: average true range % of 20 days of the near future, result days left out (as in build_ivmove.py)
    near = x.sort_values('e').groupby(['s', 'd']).head(1)
    p = {c: near.pivot_table(index='d', columns='s', values=c) for c in ('c', 'h', 'l', 'left', 'nr')}
    prev = p['c'].shift(1).where((p['left'].shift(1) >= p['left']) & ((p['c'] / p['c'].shift(1) - 1).abs() < .3))
    tr = pd.concat([p['h'] - p['l'], p['h'] - prev, prev - p['l']]).groupby(level=0).max() / p['c'] * 100
    tr = tr.where(~((p['nr'] == 0) | (p['nr'].shift(1) == 0)) & (tr > .05) & (tr < 40))
    a20 = tr.rolling(20, min_periods=14).mean().stack().rename('a20')
    y = x[x.left >= MIN_LEFT + 1].sort_values('e').groupby(['s', 'd']).head(1).join(a20, on=['d', 's'])
    y['r'] = y.iv * RANGE / y.a20
    quiet = y[(y.nr > NEAR) & y.r.notna()]
    q = quiet.groupby('d').r.agg(['median', 'size'])
    q = q[q['size'] >= 30]['median']

    print('\nmarket mood: average of all quiet stocks, one value a day, 5 trading days')
    t = x[(x.left >= 10) & (x.nr > NEAR + 1)].sort_values('e').groupby(['s', 'd']).head(1).groupby('d').r5.mean()
    day = pd.DataFrame({'q': q, 'r5': t}).dropna().reset_index()
    for name, a, b in (('dear', FULL, 9), ('normal', WEAK, FULL), ('cheap', 0, WEAK)):
        show(name, day[(day.q >= a) & (day.q < b)], 'r5')
    print('\none stock, 5 trading days')
    q5 = quiet[quiet.left >= 10]
    show('dear stock', q5[q5.r >= DEAR], 'r5')
    show('very dear stock', q5[q5.r >= SELL], 'r5')
    show('cheap stock', q5[q5.r <= CHEAP], 'r5')
    show('any stock', q5, 'r5')
    print('\nnear expiry, 1 day')
    n1 = near[near.nr > NEAR + 1]
    show('last 2 days', n1[n1.left <= 2], 'r1')
    show('last 3-5 days', n1[(n1.left > 2) & (n1.left <= 5)], 'r1')
    show('two weeks or more left', n1[n1.left >= 14], 'r1')

    print('\nheld over a result: bought the evening before, valued the evening after')
    at = {(r.s, r.d): r for r in x[x.left >= 5].sort_values('e').groupby(['s', 'd']).head(1).itertuples()}
    rows = []
    for s, v in res.items():
        past = []
        for d in v:
            i = bisect.bisect_left(days, d)
            r = at.get((s, days[i - 1])) if 0 < i < len(days) and d >= days[0] else None
            if r is None or np.isnan(r.m2):
                continue
            rows.append({'d': d, 'r2': r.r2, 'k': np.mean(past[-8:]) / (100 * r.st / r.c) if len(past) >= 4 else np.nan,
                         'beat': abs(r.m2) > 100 * r.st / r.c})
            past.append(abs(r.m2))
    e = pd.DataFrame(rows)
    show('all results', e, 'r2')
    show('price far above old moves', e[e.k < .55], 'r2')
    show('price near old moves', e[e.k >= .55], 'r2')
    print('move was bigger than the whole premium: %.1f%%' % (100 * e.beat.mean()))


if __name__ == '__main__':
    main()
