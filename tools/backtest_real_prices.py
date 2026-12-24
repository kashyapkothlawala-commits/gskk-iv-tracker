"""Backtest of every rule of collector/strategy_calls.py on REAL option prices: NSE's public daily F&O file.

  pip install numpy pandas requests
  python tools/backtest_real_prices.py [folder for the downloads] [first year] [last year]
  (2022 till now without the years; about 15 minutes the first time, 600 MB; use another folder for other years)

Downloads the daily share prices since 10 years before and the stock options of the nearest two expiries. The rules were
chosen on 2022 and later, so "2011 2021" is a test on years they have never seen. Before 2011 stock options were American.
 - signal and entry at the close; the script needs a traded ATM call and put (20+ contracts, 10+ for the longer calls)
 - exit at real opens / closes of the same strikes. An option that did not trade that day: put-call parity or the model
 - stops and targets are only checked at the open and the close; on expiry day the straddle is worth its real payoff
 - costs as in paper_calls.py (1.5 % of the premium and 0.01 % of the price, each way); profit / loss in % of the max loss
 - no result within 3 trading days (short straddles) or as in strategy_calls.py; news, deals and insiders are not in it
Prints BACKTEST for strategy_calls.py: [2022-24, 2025-26], or one entry for years before 2025.  The levels were chosen after seeing these years, so real
results can be lower. Past results, not a guarantee.
"""
import bisect
import csv
import datetime as dt
import glob
import io
import json
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'collector'))
import build_analytics as A  # noqa: E402
import backtest_strategy as B  # noqa: E402
import cycles as C  # noqa: E402
import paper_calls as P  # noqa: E402
import strategy_calls as S  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), 'nse_daily')
FIRST = int(sys.argv[2]) if len(sys.argv) > 2 else 2022
END = '%d' % (int(sys.argv[3]) + 1) if len(sys.argv) > 3 else '9'       # days before this
URL = 'https://nsearchives.nseindia.com/content/'
NEW = dt.date(2024, 7, 1)            # NSE changed the file format
SESSION = threading.local()
# demergers that data/price_breaks.csv does not have: the strikes changed, so a trade over the ex-date is not a real one
BREAKS = {('ABIRLANUVO', '2016-01-20'), ('ADANIENT', '2015-06-03'), ('ADANIENT', '2018-04-05'), ('WIPRO', '2013-04-09'), ('RELCAPITAL', '2017-09-05'),
          ('AARTIIND', '2022-10-19'), ('NMDC', '2022-10-27'), ('PEL', '2022-08-30'), ('CESC', '2018-10-30'), ('CENTURYTEX', '2019-10-11')}
with open(os.path.join(ROOT, 'data', 'price_breaks.csv')) as f:
    BREAKS |= {(r['symbol'], r['date']) for r in csv.DictReader(f)}


def broken(s, day, o, before):
    """an ex-date (split, bonus, demerger, rights) with a jump of the price"""
    return (s, day) in BREAKS and o and before and abs(o / before - 1) > 0.05


# ---------------------------------------------------------------- download

def fetch(url):
    if not hasattr(SESSION, 's'):
        SESSION.s = requests.Session()
        SESSION.s.headers['User-Agent'] = 'Mozilla/5.0'
    for i in range(4):
        try:
            r = SESSION.s.get(url, timeout=60)
            if r.status_code == 404:
                return None          # holiday
            if r.status_code == 200 and r.content[:2] == b'PK':
                z = zipfile.ZipFile(io.BytesIO(r.content))
                return pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), low_memory=False)
        except (requests.RequestException, zipfile.BadZipFile):
            pass
        time.sleep(2 + 3 * i)
    raise SystemExit('NSE did not answer: ' + url)


def download(job):
    d, kind = job
    path = os.path.join(OUT, kind, '%s.pkl' % d)
    if os.path.exists(path):
        return
    mon, seg = d.strftime('%b').upper(), {'fo': 'FO', 'cm': 'CM'}[kind]
    if d >= NEW:
        x = fetch(URL + '%s/BhavCopy_NSE_%s_0_0_0_%s_F_0000.csv.zip' % (kind, seg, d.strftime('%Y%m%d')))
    else:
        x = fetch(URL + 'historical/%s/%d/%s/%s%02d%s%dbhav.csv.zip' % ({'fo': 'DERIVATIVES', 'cm': 'EQUITIES'}[kind], d.year, mon, kind, d.day, mon, d.year))
    if x is None:
        return
    if kind == 'fo':
        if d >= NEW:
            x = x[x.FinInstrmTp == 'STO']
            x = pd.DataFrame(dict(s=x.TckrSymb, e=x.XpryDt, k=x.StrkPric, cp=x.OptnTp.str[0], o=x.OpnPric, c=x.ClsPric, v=x.TtlTradgVol))
        else:
            x = x[x.INSTRUMENT == 'OPTSTK']
            x = pd.DataFrame(dict(s=x.SYMBOL, e=pd.to_datetime(x.EXPIRY_DT, format='mixed', dayfirst=True).dt.strftime('%Y-%m-%d'),
                                  k=x.STRIKE_PR, cp=x.OPTION_TYP.str[0], o=x.OPEN, c=x.CLOSE, v=x.CONTRACTS))
        x = x[x.e.isin(sorted(x.e.unique())[:2]) & (x.v > 0)]
    elif d >= NEW:
        x = x[(x.FinInstrmTp == 'STK') & x.SctySrs.isin(['EQ', 'BE'])]
        x = pd.DataFrame(dict(s=x.TckrSymb, i=x.ISIN, o=x.OpnPric, h=x.HghPric, l=x.LwPric, c=x.ClsPric, v=x.TtlTradgVol))
    else:
        x = x[x.SERIES.isin(['EQ', 'BE'])]
        x = pd.DataFrame(dict(s=x.SYMBOL, i=x.get('ISIN'), o=x.OPEN, h=x.HIGH, l=x.LOW, c=x.CLOSE, v=x.TOTTRDQTY))
    x.reset_index(drop=True).to_pickle(path + '.part')
    os.replace(path + '.part', path)


def days_from(first):
    d = dt.date.today() if END == '9' else min(dt.date.today(), dt.date(int(END), 1, 31))       # to the end of the last series
    while d >= first:
        if d.weekday() < 5:
            yield d
        d -= dt.timedelta(1)


# ---------------------------------------------------------------- tables

def load():
    """{script: raw candles}, {(day, script): {(cp, strike): (open, close, contracts)}}, {day: expiry}, trading days"""
    files = lambda kind: sorted(glob.glob(os.path.join(OUT, kind, '*.pkl')))
    day = lambda p: os.path.basename(p)[:10]
    cm = pd.concat([pd.read_pickle(p).assign(d=day(p)) for p in files('cm')], ignore_index=True)
    up = {}

    def find(a):
        while up.setdefault(a, a) != a:
            a = up[a]
        return a
    for s, i in cm[['s', 'i']].dropna().drop_duplicates().values:       # a renamed script keeps its ISIN
        up[find('S' + s)] = find('I' + i)
    last, newest = cm.groupby('s').d.max(), {}
    for s in cm.s.unique():
        r = find('S' + s)
        if r not in newest or last[s] > last[newest[r]]:
            newest[r] = s
    name = {s: newest[find('S' + s)] for s in cm.s.unique()}
    opt, exp = {}, {}
    for p in files('fo'):
        x, d = pd.read_pickle(p), day(p)
        exp[d] = min(x.e)
        for s, g in x[x.e == exp[d]].groupby('s', sort=False):
            opt[(d, name.get(s, s))] = {(a, k): (o, c, v) for a, k, o, c, v in zip(g.cp, g.k, g.o, g.c, g.v)}
    cm['s'] = cm.s.map(name)
    cm = cm[cm.s.isin({s for _, s in opt})].sort_values(['s', 'd']).drop_duplicates(['s', 'd'], keep='last')
    px = {s: g[['d', 'o', 'h', 'l', 'c', 'v']].values.tolist() for s, g in cm.groupby('s') if len(g) >= 300}
    days = sorted(cm.d.unique())
    for d, e in exp.items():         # a holiday declared later (24-04-2014, 29-06-2023) moved the expiry to the day before
        if e <= days[-1]:
            exp[d] = days[bisect.bisect_right(days, e) - 1]
    return px, opt, exp, days


# ---------------------------------------------------------------- 1-2 day straddles

def straddles(px, opt, exp, days):
    """one row per script-day with a traded ATM straddle: profit after 1 and 2 days and what the rules look at"""
    pos, tdays, rows = {d: i for i, d in enumerate(days)}, [dt.date.fromisoformat(d) for d in days], []
    res = A.load_results(tdays[-1])
    left = {}
    for d, t in zip(days, tdays):
        e = exp.get(d) or A.next_expiry(t, tdays).isoformat()
        left[d] = pos[e] - pos[d] if e in pos else len(pd.bdate_range(d, e)) - 1
    for s, raw in px.items():
        d, n = [r[0] for r in raw], len(raw)
        dl = np.array([left[x] for x in d])
        ords = np.array([dt.date.fromisoformat(x).toordinal() for x in d])
        st = C.study(A.split_adjust([r[:] for r in raw]), dl, np.append(dl[1:], 99), np.append(ords[1:], ords[-1] + 1))
        a20, rd = C.rolling(st['tr'], 20), [x.isoformat() for x, _ in res.get(s, [])]
        for j in range(60, n - 1):
            q, sp = opt.get((d[j], s)), raw[j][4]
            both = [k for cp, k in q if cp == 'C' and ('P', k) in q] if q and dl[j] >= 1 else []
            if not both or not str(FIRST) <= d[j] < END:
                continue
            k = min(both, key=lambda k: abs(k - sp))
            c, p = q['C', k], q['P', k]
            p0 = c[1] + p[1]
            z = bisect.bisect_left(rd, d[j])
            if abs(k / sp - 1) > 0.02 or p0 < max(abs(sp - k), 0.002 * sp) or min(c[2], p[2]) < 20 or \
                    (z < len(rd) and pos[d[j]] + 3 < len(days) and rd[z] <= days[pos[d[j]] + 3]) or \
                    (z and (dt.date.fromisoformat(d[j]) - dt.date.fromisoformat(rd[z - 1])).days < 3):
                continue
            out = {'s': s, 'd': d[j], 'left': dl[j], 'rp': 100 * p0 / sp / (0.5 * a20[j] * math.sqrt(dl[j])), 'z': st['zmax'][j],
                   'gan': bool(st['on'][j] and st['conf'][j])}
            for m in (1, 2):
                if j + m >= n or m > dl[j] or pos[d[j + m]] != pos[d[j]] + m or not 0.7 < raw[j + m][1] / raw[j + m - 1][4] < 1.3 \
                        or broken(s, d[j + m], raw[j + m][1], raw[j + m - 1][4]):
                    break
                x, q1 = raw[j + m][4], opt.get((d[j + m], s), {})
                a, b, worth = q1.get(('C', k)), q1.get(('P', k)), abs(raw[j + m][4] - k)
                if dl[j] > m:
                    if not a and not b:
                        continue
                    v = a[1] + b[1] if a and b else 2 * a[1] - (x - k) if a else 2 * b[1] + (x - k)
                    worth = max(worth, v)
                out['c%d' % m] = 100 * (worth - p0 - P.cost([p0], sp) - (P.cost([worth], x) if dl[j] > m else 0)) / p0
            rows.append(out)
    return pd.DataFrame(rows)


def short_rules(T):
    T['gx'] = T.c2.where(T.left >= 2, T.c1)
    top = lambda x, n=S.DAY[1]: x.sort_values(['d', 'rp']).groupby('d').head(n)
    sets = {'EXPW': (T[(T.left == 1) & (T.rp <= S.SHORT['EXPW'])], 'c1'), 'EXP2': (T[(T.left == 2) & (T.rp <= S.SHORT['EXP2'])], 'c1'),
            'CYC': (top(T[(T.z >= S.CYCLE) & (T.rp <= S.SHORT['CYC']) & T.c1.notna()]), 'c1'), 'GAN': (top(T[T.gan & (T.rp <= S.SHORT['GAN']) & T.gx.notna()]), 'gx')}
    signal = pd.concat([x for x, _ in sets.values()]).index       # the fill: whatever is left, cheapest first
    sets['LOW'] = (top(T[~T.index.isin(signal) & (T.rp <= S.SHORT['LOW']) & T.gx.notna()], S.MIN), 'gx')
    out = {}
    for code, (x, k) in sets.items():
        x = x[x[k].notna()]
        by = x.groupby('d')[k].mean()
        print('%-5s days with a profit %d of %d; per year' % (code, (by > 0).sum(), len(by)), x.groupby(x.d.str[:4])[k].mean().round(1).to_dict())
        out[code] = [dict(n=len(g), win=round(100 * float((g[k] > 0).mean()), 1), avg=round(float(g[k].mean()), 1), worst=round(float(g[k].min())))
                     for g in (x[x.d < '2025'], x[x.d >= '2025']) if len(g)]
    return out


# ---------------------------------------------------------------- the longer calls: rules of backtest_strategy.py, real prices

def implied(p, s, k, t):
    lo, hi = 0.03, 3
    f = lambda v: P.model('C', s, k, t, v) + P.model('P', s, k, t, v)
    if not f(lo) < p < f(hi):
        return None
    for _ in range(28):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if f(m) < p else (lo, m)
    return lo


def long_rules(px, opt, exp, days):
    data = tempfile.mkdtemp()
    try:
        for k in ('px', 'old', 'sym'):
            os.makedirs(os.path.join(data, k))
        write = lambda p, o: json.dump(o, open(os.path.join(data, p), 'w'))
        raw, vol = {}, defaultdict(dict)
        for s, r in px.items():
            adj = A.split_adjust([x[:] for x in r])
            write('px/%s.json' % s.replace('&', '_'), {'symbol': s, 'd': adj})
            raw[s] = {x[0]: (x[4], x[4] / y[4]) for x, y in zip(r, adj)}
        write('px/NIFTY.json', {'symbol': 'NIFTY', 'd': [[d, 1, 1, 1, 1, 1] for d in days]})
        for (d, s), q in opt.items():
            sp = raw.get(s, {}).get(d, (0,))[0]
            both = [k for cp, k in q if cp == 'C' and ('P', k) in q and min(q['C', k][2], q['P', k][2]) >= 20]
            if sp and both and str(FIRST) <= d < END:
                k = min(both, key=lambda k: abs(k - sp))
                v = implied(q['C', k][1] + q['P', k][1], sp, k, (dt.date.fromisoformat(exp[d]) - dt.date.fromisoformat(d)).days / 365)
                if v and abs(k / sp - 1) < 0.02:
                    vol[s][d] = round(100 * v, 2)
        write('old/vol.json', vol)

        def run(t, code, hold, target, stop):
            """like backtest_strategy.run, with traded strikes and their real opens and closes"""
            s, q = t['s'], opt.get((t['d'], t['s'])) or {}
            sp, f = raw[s][t['d']]
            chain = {'spot': sp, 't': t['d'] + ' 15:30', 'exp': exp[t['d']], 'rows': []}
            by = defaultdict(dict)
            for (cp, k), (_, c, v) in q.items():
                if v >= 10 and c > 0 and k > 0:
                    by[k][cp.lower()] = {'l': c, 'v': v}
            chain['rows'] = [{'k': k, 'c': x.get('c'), 'p': x.get('p')} for k, x in by.items()]
            legs = S.build(code, chain, t['iv']) if by else None
            if not legs:
                return None
            mx, tg, sl = S.levels(code, legs, target, stop)
            top = S.shown(legs)[0]
            if mx <= 0 or (top is not None and top <= 0):
                return None
            c0, iv, end, last = P.cost([l[3] for l in legs], sp), t['iv'], None, sp / f
            for n, (r, ty, c, _) in enumerate(t['seg'][:hold], 1):
                if r[0] not in raw[s] or abs(raw[s][r[0]][1] / f - 1) > 0.02 or broken(s, r[0], r[1], last):
                    return None
                last = r[4]
                iv, q1 = c / 100 if c else iv, opt.get((r[0], s), {})

                def worth(i, spot):
                    ps = [q1[cp, k][i] if (cp, k) in q1 and q1[cp, k][i] > 0 else P.model(cp, spot, k, ty, iv) for _, cp, k, _ in legs]
                    v = max(-mx, sum(l[0] * (p - l[3]) for l, p in zip(legs, ps)))
                    return (v if top is None else min(top, v)) - c0 - P.cost(ps, spot)
                for end in ([worth(0, r[1] * f)] if r[1] else []) + [worth(1, r[4] * f)]:
                    if end <= -sl or end >= tg:
                        return 100 * end / mx, n, 'S' if end < 0 else 'T'
            return None if end is None else (100 * end / mx, n, 'E')
        A.DATA = B.DATA = data
        B.run, B.insiders = run, lambda syms: {}
        B.main()
    finally:
        shutil.rmtree(data)


def main():
    for k in ('fo', 'cm'):
        os.makedirs(os.path.join(OUT, k), exist_ok=True)
    jobs = [(d, 'fo') for d in days_from(dt.date(FIRST - 1, 12, 1))] + [(d, 'cm') for d in days_from(dt.date(max(2008, FIRST - 10), 1, 1))]
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(download, jobs))
    px, opt, exp, days = load()
    print('scripts', len(px), 'option days', len(exp), min(exp), max(exp))
    print('BACKTEST (1-2 day straddles) =', short_rules(straddles(px, opt, exp, days)))
    long_rules(px, opt, exp, days)


if __name__ == '__main__':
    main()
