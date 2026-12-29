"""TEMP, read only: can the 09:30 IV of 28 / 29 Dec 2026 be worked out from Angel One's real 1-minute prices?
Prints counts and differences only, no prices, no IVs; saves nothing."""
import datetime as dt, json, os, statistics as st, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_iv as F
import store
NAMES = ['NIFTY', 'BANKNIFTY', 'RELIANCE', 'SBIN', 'TCS', 'INFY', 'HDFCBANK', 'TATASTEEL', 'LT', 'DLF', 'BHEL', 'PFC']
api = F.Angel(); api.login()
names, monthly, spot, opt, lots, fut = F.load_master()
b = store.client()
import functools
@functools.lru_cache(None)
def candles(ex, tok, day):
    api.pace('candle', 0.4)
    j = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {'exchange': ex, 'symboltoken': tok,
        'interval': 'ONE_MINUTE', 'fromdate': day + ' 09:15', 'todate': day + ' 11:35'})
    return {r[0][11:16]: r for r in j.get('data') or []}
def iv_at(sc, cc, pc, day, e, k, hm):
    # price at hm = open of that minute's candle; only if the option really traded in that minute
    if hm not in sc or not all(hm in c and c[hm][5] > 0 for c in (cc, pc)):
        return None
    t = (dt.datetime.combine(e, dt.time(15, 30)) - dt.datetime.fromisoformat(day + 'T' + hm)).total_seconds() / (365 * 86400)
    s = sc[hm][1]
    v = [F.bs_iv(cp, c[hm][1], s, k, t) for cp, c in (('CE', cc), ('PE', pc))]
    return sum(v) / 2 if all(v) else None
for day in ('2026-12-28', '2026-12-29'):
    d = dt.date.fromisoformat(day); ok = 0; diffs = {'10:30': [], '11:30': []}; spots = 0; which = {}
    for n in NAMES:
        ms = sorted(e for e in monthly[n] if e > dt.date(2026, 12, 29)); e = ms[0]
        sc = candles('NSE', spot[n], day)
        if '09:30' not in sc: continue
        spots += 1
        ks = [k for (m, x, k, c) in opt if m == n and x == e and c == 'CE' and (m, x, k, 'PE') in opt]
        old = json.loads(b.download('sym/%s.json' % F.safe(n)))
        for hm in ('09:30', '10:30', '11:30'):
            if hm not in sc: continue
            k = min(ks, key=lambda x: abs(x - sc[hm][1]))
            v = iv_at(sc, candles('NFO', opt[(n, e, k, 'CE')], day), candles('NFO', opt[(n, e, k, 'PE')], day), day, e, k, hm)
            if hm == '09:30':
                ok += v is not None; continue
            key = 'nx' if day == '2026-12-28' else 'iv'      # the January contract's series on that day
            sv = dict((a, x) for a, x in old.get(key, [])).get(day + ' ' + hm)
            if v and sv: diffs[hm].append(abs(v - sv))
    print('RESULT', day, 'scripts', len(NAMES), 'spot 09:30', spots, 'Jan ATM IV at 09:30', ok,
          '| check against saved:', {h: (len(x), 'median diff %.2f max %.2f' % (st.median(x), max(x))) if x else 0 for h, x in diffs.items()})
print('RESULT December contracts still in the master:', sum(1 for (m, x, k, c) in opt if x == dt.date(2026, 12, 29)))
