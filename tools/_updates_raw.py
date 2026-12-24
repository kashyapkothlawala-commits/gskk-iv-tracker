"""temporary: raw NSE announcements of days 1-12 of every month, F&O scripts, printed as base64 gzip (public filings)"""
import base64, gzip, json, os, re, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'collector'))
import bse
from fetch_results import nse_session
from urllib.parse import quote
SKIP = re.compile(r'trading window|loss of (share )?cert|newspaper|esop|esos|allotment|regulation 7|reg\.? 74|duplicate|investor meet|con\. call|analysts|spurt|depositories', re.I)
s, out, bad = nse_session(), [], []
syms = sorted(bse.fo_names())
for i, sym in enumerate(syms):
    if i and i % 40 == 0:
        s = nse_session()
    n = 0
    for a, b in (('01-01-2015', '31-12-2018'), ('01-01-2019', '31-12-2021'), ('01-01-2022', '31-12-2023'), ('01-01-2024', '24-12-2026')):
        for t in range(3):
            try:
                r = s.get('https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=%s&from_date=%s&to_date=%s' % (quote(sym, safe=''), a, b), timeout=60)
                j = r.json()
                break
            except Exception as e:
                j = None
                time.sleep(3)
                s = nse_session()
        if j is None:
            bad.append((sym, a)); continue
        j = j if isinstance(j, list) else j.get('data') or []
        n += len(j)
        for x in j:
            d, t = (x.get('sort_date') or ''), (x.get('attchmntText') or '')
            if d[8:10] <= '12' and d and not SKIP.search((x.get('desc') or '') + ' ' + t[:120]):
                out.append([sym, d[:16], x.get('desc') or '', t[:260], (x.get('attchmntFile') or '').split('/')[-1]])
        time.sleep(0.5)
    if i < 5 or not n: print(sym, n, flush=True)
print('rows', len(out), 'failed', bad)
z = base64.b64encode(gzip.compress(json.dumps(out, separators=(',', ':')).encode(), 9)).decode()
print('SIZE', len(z))
for k in range(0, len(z), 4000):
    print('@@' + z[k:k + 4000])
