"""How far back do the commodity prices go in each source? Prints dates and counts only, never a price (public log)."""
import datetime as dt, os, sys, time
import requests
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'collector'))
from fetch_iv import Angel, SCRIP_MASTER
NAMES = ('NATURALGAS', 'CRUDEOIL', 'GOLD', 'SILVER', 'COPPER')
m = [r for r in requests.get(SCRIP_MASTER, timeout=120).json() if r.get('exch_seg') in ('MCX', 'NCO') and r.get('name') in NAMES]
print('types', sorted({(r['exch_seg'], r['instrumenttype']) for r in m}))
api = Angel()
api.login()
today = dt.date.today()
for r in sorted(m, key=lambda r: (r['name'], r['exch_seg'], r['expiry'])):
    if r['instrumenttype'].startswith('OPT'):
        continue
    days = []
    for a in (dt.date(2011, 1, 1), dt.date(2016, 1, 1), dt.date(2021, 1, 1), dt.date(2024, 6, 1)):
        b = min(today, a + dt.timedelta(days=1900))
        x = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {'exchange': r['exch_seg'], 'symboltoken': r['token'],
            'interval': 'ONE_DAY', 'fromdate': '%s 09:00' % a, 'todate': '%s 23:30' % b})
        days += [c[0][:10] for c in x.get('data') or []]
        time.sleep(0.5)
    days = sorted(set(days))
    print(r['name'], r['exch_seg'], r['instrumenttype'], r['symbol'], r['expiry'], len(days), days[:1], days[-1:])
for s in ('NG=F', 'CL=F', 'GC=F', 'SI=F', 'HG=F', 'INR=X'):
    try:
        x = requests.get('https://query1.finance.yahoo.com/v8/finance/chart/' + s, params={'period1': 0, 'period2': int(time.time()), 'interval': '1d'},
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=60)
        t = x.json()['chart']['result'][0]['timestamp']
        print('yahoo', s, x.status_code, len(t), dt.date.fromtimestamp(t[0]), dt.date.fromtimestamp(t[-1]))
    except Exception as e:  # noqa: BLE001
        print('yahoo', s, type(e).__name__)
