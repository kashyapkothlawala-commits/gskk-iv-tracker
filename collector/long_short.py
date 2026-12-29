"""Long-Short Trial: a 3-month paper test of a stock ranking model (page longshort.html). No order is ever placed.

41 weak signals of every F&O stock (price, volume, open interest, options, all from NSE's daily files) are joined by one
fixed model (long_short_model.npz, made by tools/backtest_longshort.py). It ranks the stocks by the move it expects over the
next 5 trading days against the other stocks.
  list    every 5 trading days, after NSE has published the day's files: the 10 strongest stocks long, the 10 weakest short,
          in the stock future whose expiry lies after the 5 days. Not in the F&O ban, futures turnover 10 crore a day or more.
  entry   the opening price of the NEXT trading day. A list is only made before that day's market opens (9:15), so no price
          is known when the names are chosen. A name that stays in the next list is held on and costs nothing extra.
  exit    the opening price of the day on which the next list starts.
  result  two ways: 1 lot of each future in rupees, and "pct": 100 rupees long against 100 rupees short with the market risk
          (beta) of the two sides made equal, which is how the past-data test counted. Both after costs (COST a side).
The model and these rules stay as they are for the whole trial (LISTS lists), otherwise the trial proves nothing.

State: long_short.json in the private bucket 'owner'. Only the chosen names are kept from run to run; every price and result
is worked out again from NSE's files. The repo and its Actions logs are public: print counts only, never scripts or prices.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY. Runs in long-short.yml.
"""
import csv
import datetime as dt
import glob
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
FILE, MODEL = 'long_short.json', os.path.join(HERE, 'long_short_model.npz')
CACHE = os.path.join(ROOT, '.long_short_cache')
SIDE, HOLD, LISTS = 10, 5, 13          # names a side, trading days, lists (13 x 5 days = about 3 months)
COST = 0.00062                         # a side: taxes and charges 0.032 % (futures STT 0.05 % on the sale) + 0.03 % slippage
TURNOVER = 1e8                         # rupees a day, middle value of 20 days
WINDOW = 300                           # trading days of files that the signals need
NSE = 'https://nsearchives.nseindia.com/content/'
# past-data test (tools/backtest_longshort.py): % a year of one side after costs; w = its usual result over 65 trading days
STATS = {'y': [['2006-10', 54], ['2011-15', 35], ['2016-19', 41], ['2020-23', 14], ['2024-26', 17]], 'mid': 4.2, 'lo': -5.4, 'hi': 14.3, 'up': 74}

NEW = {'TckrSymb': 'sym', 'XpryDt': 'exp', 'StrkPric': 'k', 'OptnTp': 't', 'OpnPric': 'o', 'HghPric': 'h', 'LwPric': 'l', 'ClsPric': 'c',
       'SttlmPric': 's', 'TtlTradgVol': 'v', 'OpnIntrst': 'oi', 'TtlTrfVal': 'val', 'NewBrdLotQty': 'lot', 'FinInstrmTp': 'typ'}
OLD = {'SYMBOL': 'sym', 'EXPIRY_DT': 'exp', 'STRIKE_PR': 'k', 'OPTION_TYP': 't', 'OPTIONTYPE': 't', 'OPEN': 'o', 'HIGH': 'h', 'LOW': 'l',
       'CLOSE': 'c', 'SETTLE_PR': 's', 'CONTRACTS': 'v', 'OPEN_INT': 'oi', 'VAL_INLAKH': 'val', 'INSTRUMENT': 'typ'}


# ---------------------------------------------------------------- NSE files

def url(kind, d):
    return NSE + '%s/BhavCopy_NSE_%s_0_0_0_%s_F_0000.csv.zip' % (kind, kind.upper(), d.strftime('%Y%m%d'))


def fetch(u, tries=4):
    """the bytes, None when NSE has no such file"""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except OSError:
            pass
        time.sleep(2 + 3 * i)
    raise RuntimeError('NSE did not answer')


def unzip(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    return z.read(z.namelist()[0])


def futures(blob, day):
    """one line per stock and future (the next 3 expiries), with sums of the options of the same expiry"""
    b = unzip(blob)
    new = b[:6] == b'TradDt'
    names = NEW if new else OLD
    d = pd.read_csv(io.BytesIO(b), usecols=lambda c: c.strip() in names, low_memory=False)
    d.columns = [names[c.strip()] for c in d.columns]
    d = d[d.typ.isin(['STF', 'STO', 'FUTSTK', 'OPTSTK']) & d.exp.notna()].copy()
    for c in ['k', 'o', 'h', 'l', 'c', 's', 'v', 'oi', 'val'] + (['lot'] if new else []):
        d[c] = pd.to_numeric(d[c], errors='coerce')
    e = d.exp.unique()
    d['exp'] = d.exp.map(dict(zip(e, pd.to_datetime(e, format='%Y-%m-%d' if new else 'mixed'))))
    f = d.typ.isin(['STF', 'FUTSTK'])
    fut = d[f].sort_values(['sym', 'exp']).copy()
    if not new:                                   # old files have no lot size: value / average price / contracts
        fut['val'] *= 1e5
        fut['lot'] = fut.val / ((fut.h + fut.l + fut.c) / 3).replace(0, np.nan) / fut.v.replace(0, np.nan)
    fut['m'] = fut.groupby('sym').cumcount() + 1
    fut = fut[fut.m <= 3][['sym', 'exp', 'm', 'o', 'h', 'l', 'c', 's', 'val', 'oi', 'lot']]
    opt = d[~f].merge(fut[fut.m <= 2][['sym', 'exp', 'm', 's']].rename(columns={'s': 'fut'}), on=['sym', 'exp'])
    opt['call'] = opt.t.astype(str).str[0] == 'C'
    a = opt.groupby(['sym', 'm', 'call'])[['v', 'oi']].sum().unstack('call')
    a.columns = [x + ('c' if y else 'p') for x, y in a.columns]
    near = opt[((opt.k / opt.fut - 1).abs() < .12) & (opt.v > 0)]
    w = near.pivot_table(index=['sym', 'm', 'k', 'fut'], columns='call', values='c', aggfunc='first').reset_index()
    if len(w) and True in w and False in w:
        w['x'] = w.k / w.fut - 1
        atm = w.dropna(subset=[True, False]).assign(dk=lambda q: q.x.abs()).sort_values('dk').groupby(['sym', 'm']).first()
        r = pd.DataFrame({'st': (atm[True] + atm[False]) / atm.fut, 'par': (atm[True] - atm[False] + atm.k - atm.fut) / atm.fut})
        put = w[(w.x < -.03) & (w.x > -.08)].assign(z=lambda q: q[False] / q.fut).groupby(['sym', 'm']).z.mean()
        call = w[(w.x > .03) & (w.x < .08)].assign(z=lambda q: q[True] / q.fut).groupby(['sym', 'm']).z.mean()
        r['skew'] = np.log(put / call).reindex(r.index)
        a = a.join(r)
    fut = fut.merge(a.reset_index(), on=['sym', 'm'], how='left')
    fut['date'] = pd.Timestamp(day)
    return fut


def shares(blob, day):
    d = pd.read_csv(io.BytesIO(unzip(blob)), low_memory=False)
    d.columns = d.columns.str.strip()
    if 'TckrSymb' in d:
        d = d[d.SctySrs.isin(['EQ', 'BE'])][['TckrSymb', 'ClsPric', 'TtlTrfVal']]
    else:
        d = d[d.SERIES.isin(['EQ', 'BE'])][['SYMBOL', 'CLOSE', 'TOTTRDVAL']]
    d.columns = ['sym', 'sc', 'sval']
    return d.assign(date=pd.Timestamp(day))


def load_days(today, n=WINDOW):
    """(futures table, share table) of the last n trading days; days already read come from the cache folder"""
    os.makedirs(CACHE, exist_ok=True)

    def one(d):
        p = os.path.join(CACHE, '%s.pkl' % d)
        if os.path.exists(p):
            return pd.read_pickle(p)
        fo, cm = fetch(url('fo', d)), fetch(url('cm', d))
        if not fo or not cm:
            return None
        x = futures(fo, d)
        r = (x, shares(cm, d).merge(x[['sym']].drop_duplicates(), on='sym'))
        pd.to_pickle(r, p)
        return r
    days = [today - dt.timedelta(i) for i in range(int(n * 1.55))]
    with ThreadPoolExecutor(4) as ex:
        got = [(d, r) for d, r in zip(days, ex.map(one, days)) if r is not None][:n]
    keep = {str(d) for d, _ in got}
    for p in glob.glob(os.path.join(CACHE, '*.pkl')):
        if os.path.basename(p)[:-4] not in keep:
            os.remove(p)
    if len(got) < n:
        raise RuntimeError('only %d of %d days of NSE files' % (len(got), n))
    return pd.concat([r[0] for _, r in got], ignore_index=True), pd.concat([r[1] for _, r in got], ignore_index=True)


def load_breaks():
    with open(os.path.join(ROOT, 'data', 'price_breaks.csv'), encoding='utf-8') as f:
        return {(r['symbol'], r['date']) for r in csv.DictReader(f)}


def load_sectors():
    out = {}
    for n in ('sectors', 'sectors_extra'):
        with open(os.path.join(ROOT, 'data', n + '.csv'), encoding='utf-8') as f:
            out.update((r['symbol'], r['sector']) for r in csv.DictReader(f))
    return out


# ---------------------------------------------------------------- signals

def next_day(x, days, breaks):
    """adds the same contract's prices of the next trading day; adj = shares after / before a split or bonus. The exchange
    closes a contract at the last price before a demerger, so that jump is no profit or loss (next prices empty)"""
    x['i'] = x.date.map({d: i for i, d in enumerate(days)})
    x = x.sort_values(['sym', 'exp', 'i'])
    g = x.groupby(['sym', 'exp'])
    for c in ('o', 's', 'lot', 'i'):
        x['n_' + c] = g[c].shift(-1)
    lot, jump = x.n_lot / x.lot, x.n_o / x.s
    fits = (lot * jump - 1).abs() < .12
    x['adj'] = np.where(((lot > 1.08) & (jump < .95) | (lot < .93) & (jump > 1.05)) & fits, lot, 1.0)
    far = ((x.n_o * x.adj / x.s - 1).abs() > .2) & (x.n_o > 0) & (x.s > 0)
    nd = pd.Series(list(days) + [pd.NaT]).dt.strftime('%Y-%m-%d')
    hit = [bool(a) and (s, nd[int(i) + 1]) in breaks for a, s, i in zip(far, x.sym, x.i)]
    x.loc[hit, ['n_o', 'n_s']] = np.nan
    return x


def signals(x, cm, breaks, sectors):
    """{signal name: table day x stock}, always higher = expected stronger or a plain measure; and the prices for the test"""
    days = sorted(x.date.unique())
    T = len(days)
    x = next_day(x, days, breaks)
    # trading days left: past expiries by the real calendar, coming ones by weekdays
    last = {e: (np.searchsorted(days, e, 'right') - 1 if e <= days[-1] else
                T - 1 + int(np.busday_count(days[-1].date(), e.date()))) for e in x.exp.unique()}
    x['dte'] = x.exp.map(last) - x.i
    held = x[(x.dte >= 3) & (x.s > 0)].sort_values(['sym', 'i', 'm']).drop_duplicates(['sym', 'i']).copy()
    ok = held.n_i == held.i + 1
    first = held.o.where(held.o > 0)
    nxt = held.n_o.where(held.n_o != 0, held.n_s)
    held['roo'] = (nxt * held.adj / first - 1).where(ok)          # open to next open
    held['rcc'] = (held.n_s * held.adj / held.s - 1).where(ok)
    held['ron'] = (nxt * held.adj / held.s - 1).where(ok)

    def tab(c, d=held):
        return d.drop_duplicates(['sym', 'i']).pivot(index='i', columns='sym', values=c).reindex(range(T))
    st = tab('s')
    cols = st.columns

    def tot(c):
        return x.assign(z=c).groupby(['sym', 'i']).z.sum().unstack('sym').reindex(index=range(T), columns=cols)

    def share(c):
        d = cm.assign(i=cm.date.map({d: i for i, d in enumerate(days)})).sort_values('sval').drop_duplicates(['sym', 'i'], keep='last')
        return d[d.sym.isin(cols)].pivot(index='i', columns='sym', values=c).reindex(index=range(T), columns=cols)
    r, on = tab('rcc').shift(1), tab('ron').shift(1)              # the return that ended on this day
    intr = (1 + r) / (1 + on) - 1
    val, oi, sc, sval = tot(x.val), tot(x.oi), share('sc'), share('sval')
    one, two = x[x.m == 1], x[x.m == 2]
    s1, s2, d1, d2 = (tab(c, d).reindex(columns=cols) for c, d in (('s', one), ('s', two), ('dte', one), ('dte', two)))
    hi, lo = tab('h'), tab('l')
    lr = np.log1p(r.clip(-.5, 1))
    level = lr.fillna(0).cumsum().where(r.notna())

    def total(n, a=lr, skip=0):
        return a.shift(skip).rolling(n, min_periods=int(n * .8)).sum()
    mk = r.mean(axis=1)
    vol, vol60 = r.rolling(20, min_periods=15).std(), r.rolling(60, min_periods=45).std()
    beta = r.rolling(120, min_periods=80).cov(mk).div(mk.rolling(120, min_periods=80).var(), axis=0)
    own = r - beta.mul(mk, axis=0)
    sec = pd.Series({c: sectors.get(c, 'NA') for c in cols})

    def sector(a):
        b = a.T.groupby(sec).transform('mean').T
        b.loc[:, sec == 'NA'] = np.nan
        return b
    F = {}
    F['rev1'], F['rev5'], F['rev5v'], F['on1'], F['intr1'] = -r, -total(5), -total(5) / vol, -on, -intr
    F['rev1s'] = -(r - sector(r)).fillna(r.sub(mk, axis=0))
    F['mom20'], F['mom60'], F['mom120'], F['mom250'] = total(20, skip=1), total(60, skip=5), total(120, skip=10), total(230, skip=20)
    F['imom60'], F['secmom20'], F['secrev5'] = total(60, own, 5) / vol60, sector(total(20)), -sector(total(5))
    F['on20'] = np.log1p(on).rolling(20, min_periods=15).sum()
    F['in20'] = np.log1p(intr.clip(-.5, 1)).rolling(20, min_periods=15).sum()
    F['hi250'] = level - level.rolling(250, min_periods=180).max()
    F['lo60'] = level - level.rolling(60, min_periods=45).min()
    F['lowvol'], F['lowbeta'] = -vol60, -beta
    F['max20'], F['skew60'] = -r.rolling(20, min_periods=15).max(), -r.rolling(60, min_periods=45).skew()
    F['clv'] = -((2 * st - hi - lo) / (hi - lo).replace(0, np.nan))
    vs = np.log(val / val.rolling(20, min_periods=15).median())
    F['vshock'], F['vsret'] = vs, vs * r / vol
    F['svret'] = np.log(sval / sval.rolling(20, min_periods=15).median()) * np.sign(r)
    oc, oc5 = np.log(oi / oi.shift(1)).clip(-.5, .5), np.log(oi / oi.shift(5)).clip(-1, 1)
    F['oich'], F['oiret'], F['oi5'], F['oi5ret'] = oc, oc * np.sign(r), oc5, oc5 * np.sign(total(5))
    F['fs'] = np.log(val / sval)
    F['basis'] = (st / sc - 1) * 100
    F['basis_ch'] = F['basis'] - F['basis'].rolling(10, min_periods=6).mean()
    F['term'] = (s2 / s1 - 1) / (d2 - d1)
    n = x[(x.m <= 2) & x.st.notna() & (x.dte >= 4)].sort_values(['sym', 'i', 'm']).drop_duplicates(['sym', 'i']).copy()
    n['iv'], n['pc'], n['pv'] = n.st / np.sqrt(n.dte), np.log((n.oip + 1) / (n.oic + 1)), np.log((n.vp + 1) / (n.vc + 1))
    iv, skew = tab('iv', n).reindex(columns=cols), tab('skew', n)
    F['iv'], F['ivrv'], F['ivch5'] = -iv, -iv / vol, -np.log(iv / iv.shift(5))
    F['skew'], F['skewch'] = -skew, -(skew - skew.rolling(10, min_periods=5).mean())
    F['par'], F['pcoi'], F['pcv'] = tab('par', n), tab('pc', n), -tab('pv', n)
    trade = (val.rolling(20, min_periods=15).median() > TURNOVER) & st.notna()
    # each signal becomes the stock's place among the day's tradable stocks, -0.5 .. +0.5; unknown = the middle
    X = np.stack([(v.reindex(columns=cols).replace([np.inf, -np.inf], np.nan).where(trade).rank(axis=1, pct=True) - .5)
                  .fillna(0).values.astype('float32') for v in F.values()], -1)
    return {'names': list(F), 'X': X, 'trade': trade, 'beta': beta, 'roo': tab('roo'), 'exp': tab('exp'), 'days': days, 'cols': list(cols), 'x': x}


# ---------------------------------------------------------------- model: small decision trees kept as plain arrays

def save_model(m, names, path=MODEL):
    trees = [p[0].nodes for p in m._predictors]
    n = np.concatenate(trees)
    np.savez_compressed(path, names=np.array(names), start=np.cumsum([0] + [len(t) for t in trees]), base=np.ravel(m._baseline_prediction)[:1],
                        value=n['value'], feat=n['feature_idx'].astype('int16'), thr=n['num_threshold'], left=n['left'].astype('int16'),
                        right=n['right'].astype('int16'), leaf=n['is_leaf'].astype(bool))


def predict(X, names, path=MODEL):
    m = np.load(path)
    if list(m['names']) != list(names):
        raise RuntimeError('the model was made with other signals')
    out, rows = np.full(len(X), float(m['base'][0])), np.arange(len(X))
    for a, b in zip(m['start'][:-1], m['start'][1:]):
        leaf, feat, thr, left, right = (m[k][a:b] for k in ('leaf', 'feat', 'thr', 'left', 'right'))
        at = np.zeros(len(X), int)
        while not leaf[at].all():
            go = np.where(X[rows, feat[at]] <= thr[at], left[at], right[at])
            at = np.where(leaf[at], at, go)
        out += m['value'][a:b][at]
    return out


# ---------------------------------------------------------------- the paper book

def balance(bl, bs):
    """rupees of the long and the short side (200 together) that give both sides the same market risk"""
    bl, bs = max(bl, .2), max(bs, .2)
    k = 2 / (1 / bl + 1 / bs)
    return k / bl, k / bs


def choose(S, ban, exits_after):
    """the next list from the last day's signals: {'exp', 'wl', 'ws', 'n': [[script, side, lot, close], ...]}"""
    x = S['x'][S['x'].date == S['days'][-1]]
    ok = x[(x.exp > pd.Timestamp(exits_after)) & (x.val > 0) & (x.lot > 0) & (x.s > 0)].sort_values(['sym', 'exp']).drop_duplicates('sym').set_index('sym')
    t = S['trade'].iloc[-1].values
    score = predict(S['X'][-1], S['names'])
    q = sorted(((score[j], s) for j, s in enumerate(S['cols']) if t[j] and s in ok.index and s not in ban), reverse=True)
    if len(q) < 4 * SIDE:
        raise RuntimeError('only %d stocks to choose from' % len(q))
    top, low = [s for _, s in q[:SIDE]], [s for _, s in q[::-1][:SIDE]]
    b = S['beta'].iloc[-1].fillna(1)
    wl, ws = balance(b[top].mean(), b[low].mean())
    return {'wl': round(wl, 4), 'ws': round(ws, 4), 'of': len(q),
            'n': [[s, d, str(ok.exp[s].date()), int(ok.lot[s]), float(ok.s[s])] for d, g in ((1, top), (-1, low)) for s in g]}


def value(lists, x, days):
    """prices and results of every list, and the running total per day: (lists for the page, [[day, rupees, pct], ...])"""
    days = [str(d.date()) for d in days]
    x = x[x.date >= pd.Timestamp(min([q['sig'] for q in lists] or ['2999-01-01']))]
    P = {k: g.set_index(g.date.dt.strftime('%Y-%m-%d')) for k, g in x.groupby([x.sym, x.exp.dt.strftime('%Y-%m-%d')])}
    start = [next((d for d in days if d > q['sig']), None) for q in lists]      # the first trading day after the list was made
    out, rs, pct = [], {}, {}
    for k, q in enumerate(lists):
        a = start[k]
        b = start[k + 1] if k + 1 < len(lists) else None
        if b is None and k == LISTS - 1 and a:                    # the last list ends after HOLD days
            b = (days[days.index(a):] + [None] * HOLD)[HOLD]
        keys = [{(n[0], n[1], n[2]) for n in lists[j]['n']} if 0 <= j < len(lists) else set() for j in (k - 1, k + 1)]
        rows = []
        for s, side, exp, lot, close in q['n']:
            r = {'s': s, 'd': side, 'e': exp, 'lot': lot, 'c': close}
            rows.append(r)
            g = P.get((s, exp))
            if a is None or g is None or a not in g.index:
                continue
            p0 = g.o[a] if g.o[a] > 0 else g.s[a]
            w = q['wl' if side > 0 else 'ws'] / SIDE * 100
            paid = 0 if (s, side, exp) in keys[0] else COST
            f, prev, last = 1.0, 0.0, None
            span = [d for d in days if d >= a and (b is None or d <= b)]
            for i, d in enumerate(span):
                if d not in g.index:                              # renamed or no longer traded: stays at the last price
                    r['x'] = 1
                    break
                if i:                                             # split / bonus since the day before; demerger: closed at the last price
                    y = g.loc[span[i - 1]]
                    if not y.n_s > 0:
                        r['x'] = 1
                        break
                    f *= y.adj
                end = d == b
                last = (g.o[d] if g.o[d] > 0 else g.s[d]) if end else g.s[d]
                m = side * (last * f / p0 - 1) - paid * 1.0
                if end and (s, side, exp) not in keys[1]:
                    m -= COST * last * f / p0
                rs[d] = rs.get(d, 0) + (m - prev) * p0 * lot
                pct[d] = pct.get(d, 0) + (m - prev) * w
                prev = m
            r.update(p0=round(float(p0), 2), p1=round(float(last * f), 2), rs=round(float(prev * p0 * lot)), pc=round(float(100 * prev), 2))
        out.append({'sig': q['sig'], 'a': a, 'b': b, 'of': q['of'], 'wl': q['wl'], 'ws': q['ws'], 'n': rows,
                    'rs': sum(r.get('rs', 0) for r in rows) if a else None,
                    'pc': round(sum(r.get('pc', 0) * q['wl' if r['d'] > 0 else 'ws'] / SIDE for r in rows), 2) if a else None})
    tot, day = [0.0, 0.0], []
    end = out[-1]['b'] if len(out) == LISTS and out[-1]['b'] else '9999'
    for d in [d for d in days if start and start[0] and start[0] <= d <= end]:
        tot = [tot[0] + rs.get(d, 0), tot[1] + pct.get(d, 0)]
        day.append([d, round(tot[0]), round(tot[1], 2)])
    return out, day


def trading_after(d, n, off):
    """the n-th trading day after d (weekends and NSE holidays left out)"""
    while n:
        d += dt.timedelta(1)
        n -= d.weekday() < 5 and d not in off
    return d


def banned():
    t = (fetch(NSE + 'fo/fo_secban.csv') or b'').decode('utf-8', 'replace')
    return {q[1].strip() for q in csv.reader(t.splitlines()[1:]) if len(q) > 1}


def due(lists, days, now, off):
    """is it time for a new list? The last day must be the last trading day, and the next one must not have opened"""
    last = days[-1].date()
    if len(lists) >= LISTS or lists and lists[-1]['sig'] >= str(last):
        return False
    if lists:
        since = [d for d in days if str(d.date()) > lists[-1]['sig']]
        if len(since) < HOLD:
            return False
    return now.replace(tzinfo=None) < dt.datetime.combine(trading_after(last, 1, off), dt.time(9, 15))


def run(book, x, cm, now, off, ban):
    """(the state to save, was a list added)"""
    S = signals(x, cm, load_breaks(), load_sectors())
    lists, last = book.get('lists', []), S['days'][-1].date()
    add = due(lists, S['days'], now, off)
    if add:
        # the future must live past the day of the exit, with 2 days to spare
        q = choose(S, ban(), trading_after(last, HOLD + 3, off))
        lists = lists + [{'sig': str(last), 'made': now.strftime('%Y-%m-%d %H:%M'), **q}]
    show, day = value(lists, S['x'], S['days'])
    nxt = trading_after(last, 1, off)
    return {'updated': now.strftime('%Y-%m-%d %H:%M'), 'asof': str(last), 'next': str(nxt), 'max': LISTS, 'hold': HOLD, 'cost': COST,
            'stats': STATS, 'lists': lists, 'show': show, 'day': day}, add


def main():
    from paper_calls import storage
    from strategy_calls import FIXED, holidays
    now = dt.datetime.now(IST)
    b = storage()
    if not b:
        print('long-short: no Supabase secrets, skipped')
        return
    # a failed read must stop the run: an empty book would start the trial again and lose its record
    book = json.loads(b.download(FILE)) if any(f['name'] == FILE for f in b.list('', {'limit': 1000})) else {}
    x, cm = load_days(now.date())
    off = holidays(now) | {dt.date(y, m, d) for y in (now.year, now.year + 1) for m, d in FIXED}
    if len(book.get('lists', [])) >= LISTS and book['show'][-1].get('b'):
        print('long-short: the trial is over')
        return
    book, add = run(book, x, cm, now, off, banned)
    b.upload(FILE, json.dumps(book, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('long-short: data to %s, %d of %d lists%s, %d days counted' % (book['asof'], len(book['lists']), LISTS, ' (new list)' if add else '', len(book['day'])))


if __name__ == '__main__':
    main()
