"""MCX candles of Angel One against the US future: how far back, and are the tops / bottoms on the same dates?
Prints dates, counts and correlation only, never a price (public log)."""
import datetime as dt, os, sys, time
import numpy as np
import requests
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'collector'))
from fetch_iv import Angel, SCRIP_MASTER
import build_mcx as M
from cycles import pivots
m = [r for r in requests.get(SCRIP_MASTER, timeout=120).json() if r.get('exch_seg') == 'MCX' and r.get('name') in M.US]
print('types', sorted({r['instrumenttype'] for r in m}))
api = Angel()
api.login()
today = dt.date.today()
near = {}
for r in m:
    if r['instrumenttype'].startswith('OPT'):
        continue
    x = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {'exchange': 'MCX', 'symboltoken': r['token'],
        'interval': 'ONE_DAY', 'fromdate': '%s 09:00' % (today - dt.timedelta(days=1900)), 'todate': '%s 23:30' % today}, tries=1)
    rows = [[c[0][:10], *c[1:5]] for c in x.get('data') or []]
    print(r['name'], r['instrumenttype'], r['symbol'], r['expiry'], len(rows), rows[0][0] if rows else str(x.get('message'))[:60], rows[-1][0] if rows else '')
    if rows and r['instrumenttype'].startswith('FUT'):
        e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date().isoformat()
        for c in rows:
            if c[0] not in near.setdefault(r['name'], {}) or e < near[r['name']][c[0]][0]:
                near[r['name']][c[0]] = (e, c)
    time.sleep(0.6)
for n, t in M.US.items():
    us, a = M.candles(t), near.get(n)
    if not a:
        continue
    mc = [a[d][1] for d in sorted(a)]
    U = {r[0]: r for r in us}
    both = [r for r in mc if r[0] in U]
    ret = lambda v: np.diff(np.log([r[4] for r in v]))
    x, y = ret(both), ret([U[r[0]] for r in both])
    lag = ret([U[r[0]] for r in both])[:-1]
    print('MCX/US', n, len(both), 'days; same-day correlation %.2f, with the US day before %.2f' % (np.corrcoef(x, y)[0, 1], np.corrcoef(x[1:], lag)[0, 1]))
    for w in (5, 20):
        f = lambda v: sorted(v[i][0] for i, _ in pivots(np.array([r[2] for r in v]), np.array([r[3] for r in v]), w))
        ix = {r[0]: i for i, r in enumerate(both)}
        A, B = f(both), f([U[r[0]] for r in both])
        dist = [min((abs(ix[p] - ix[q]) for q in B), default=99) for p in A]
        print('   turns of', w, 'days: MCX', len(A), 'US', len(B), 'same day', sum(d == 0 for d in dist), 'one day apart', sum(d == 1 for d in dist), 'more', sum(d > 1 for d in dist))
