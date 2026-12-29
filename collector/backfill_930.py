"""ONE TIME: fill the 09:30 slot of 28 and 29 Dec 2026 (GitHub started the runs too late) from Angel One's real
1-minute candles. The owner approved it on 29-12-2026. IV = Black-Scholes from the price at which the ATM CE and PE
really traded in the 09:30 minute; a script without a trade in both stays empty. Nothing saved is replaced.
Each series is first checked against the site's own 10:30 reading, worked out the same way (same candles).
Logs counts and differences only (public log)."""
import datetime as dt, json, os, statistics as st, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_iv as F

D28, D29 = '2026-12-28', '2026-12-29'
DEC = dt.date(2026, 12, 29)
SLOT, CHK = '09:30', '10:30'
t0 = time.time()
api = F.Angel(); api.login()
names, monthly, spot, opt, lots, fut = F.load_master()
calls = [0, 0]


C, lock, LIMIT = {}, threading.Lock(), 40 * 60      # stop asking after 40 minutes and use what came


def fetch(job):
    """three calls at a time, but never more than one new call every 0.38 s in all (Angel's limit is 3 a second)"""
    ex, tok = job
    if job in C or time.time() - t0 > LIMIT:
        return
    with lock:
        api.pace('candle', 0.38)
    a = time.time()
    j = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
        'exchange': ex, 'symboltoken': tok, 'interval': 'ONE_MINUTE',
        'fromdate': D28 + ' 09:15', 'todate': D29 + ' 10:35'}, tries=6)
    with lock:
        calls[0] += 1
        calls[1] += not j.get('status')
        took.append(time.time() - a)
    if j.get('status'):
        C[job] = {(r[0][:10], r[0][11:16]): r for r in j.get('data') or []}


took = []


def candles(ex, tok):
    return C.get((ex, tok), {})


def fetch_all(jobs):
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, dict.fromkeys(jobs)))


strikes = {}
for (m, x, k, cp) in opt:
    if cp == 'CE' and (m, x, k, 'PE') in opt:
        strikes.setdefault((m, x), []).append(k)
fetch_all([('NSE', F.VIX_TOKEN)] + [('NSE', spot[n]) for n in names if spot.get(n)])
jobs = []
for n in names:
    ms = sorted(e for e in monthly[n] if e >= DEC)
    c = candles('NSE', spot.get(n))
    for day, e in [(D29, x) for x in ms[1:2]] + [(D28, x) for x in ms[1::-1]]:
        if c.get((day, SLOT)) and strikes.get((n, e)):
            k = min(strikes[(n, e)], key=lambda x: abs(x - c[(day, SLOT)][1]))
            jobs += [('NFO', opt[(n, e, k, 'CE')]), ('NFO', opt[(n, e, k, 'PE')])]
fetch_all(jobs)


def at(ce, pe, sp, day, hm, e, k):
    """(ce iv, pe iv, straddle) at hm, or None: open of that minute, only when both really traded in it"""
    a, b = ce.get((day, hm)), pe.get((day, hm))
    if not a or not b or not a[5] or not b[5]:
        return None
    t = (dt.datetime.combine(e, dt.time(15, 30)) - dt.datetime.fromisoformat(day + 'T' + hm)).total_seconds() / (365 * 86400)
    v = F.bs_iv('CE', a[1], sp, k, t), F.bs_iv('PE', b[1], sp, k, t)
    return (v[0], v[1], a[1] + b[1]) if all(v) else None


new, diffs, px = {}, {}, {}
for n in names:
    path = os.path.join(F.SYM_DIR, F.safe(n) + '.json')
    if not spot.get(n) or not os.path.exists(path):
        continue
    old = json.load(open(path))
    s = candles('NSE', spot[n])
    ms = sorted(e for e in monthly[n] if e >= DEC)
    if DEC not in ms or len(ms) < 2:
        continue
    for day, key, skey, e in ((D28, 'iv', 'st', ms[0]), (D28, 'nx', 'stx', ms[1]), (D29, 'iv', 'st', ms[1])):
        c = s.get((day, SLOT))
        ts = day + ' ' + SLOT
        have = dict((r[0], r[1]) for r in old.get(key, []))
        if not c or ts in have:
            continue
        sp = c[1]
        px[(n, ts)] = sp
        ks = strikes.get((n, e))
        if not ks:
            continue
        k = min(ks, key=lambda x: abs(x - sp))
        ce, pe = candles('NFO', opt[(n, e, k, 'CE')]), candles('NFO', opt[(n, e, k, 'PE')])
        v = at(ce, pe, sp, day, SLOT, e, k)
        ref = have.get(day + ' ' + CHK)
        c2 = s.get((day, CHK))
        if c2 and ref and min(ks, key=lambda x: abs(x - c2[1])) == k:   # same ATM strike at 10:30: check the method
            w = at(ce, pe, c2[1], day, CHK, e, k)
            if w:
                diffs.setdefault((day, key), []).append(abs((w[0] + w[1]) / 2 / ref - 1) * 100)
        if v:
            new.setdefault((day, key), []).append((n, ts, v, skey, sp, k, ref))
print('RESULT scripts %d, candle calls %d (failed %d), %.0f s' % (len(names), calls[0], calls[1], time.time() - t0),
      'median %.1f s a call, wanted %d, got %d' % (st.median(took), len(set(jobs)), sum(j in C for j in set(jobs))))
if calls[1] > calls[0] * 0.05:
    sys.exit('RESULT too many failed calls, nothing saved')

saved = 0
for (day, key), rows in sorted(new.items()):
    d = sorted(diffs.get((day, key), []))
    med = st.median(d) if d else 999
    good = len(d) >= 30 and med <= 3
    # a price far from the script's own 10:30 reading (thin trade): left empty, not guessed
    keep = [r for r in rows if r[6] and abs((r[2][0] + r[2][1]) / 2 / r[6] - 1) <= 0.25]
    print('RESULT', day, key, 'traded at 09:30: %d, kept %d | 10:30 check on %d scripts: median %.1f %%, 90th %.1f %%' % (
        len(rows), len(keep), len(d), med, d[int(len(d) * .9)] if d else 999), '| SAVE' if good else '| NOT SAVED')
    if not good:
        continue
    for n, ts, v, skey, sp, k, _ in keep:
        F.save(n, ts, round((v[0] + v[1]) / 2, 2), key)
        if key == 'iv':
            F.save(n, ts, [round(v[0], 2), round(v[1], 2)], 'cp')
            F.save(n, ts, round(sp, 2), 'px')
        F.save(n, ts, round(v[2], 2), skey)
        saved += 1
vix = candles('NSE', F.VIX_TOKEN)
for day in (D28, D29):
    c = vix.get((day, SLOT))
    if c:
        F.save('INDIAVIX', day + ' ' + SLOT, round(c[1], 2))
    print('RESULT India VIX', day, bool(c))
print('RESULT readings saved', saved)
if not saved:
    sys.exit(1)
