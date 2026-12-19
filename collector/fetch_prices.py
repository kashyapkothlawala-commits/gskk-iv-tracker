"""Daily OHLC of every F&O script (and NIFTY/BANKNIFTY) from Angel One historical candles.

Normal run (after market close): refreshes the last 10 days.
BACKFILL=1: downloads everything from 2016-01-01 (first time only).
Writes docs/data/px/<SYMBOL>.json  {"symbol":..., "d":[[date,o,h,l,c,volume],...]}
"""
import datetime as dt, json, os, time
from fetch_iv import Angel, load_master, safe, IST, ROOT, DRY_RUN

PX_DIR = os.path.join(ROOT, 'docs', 'data', 'px')
START = dt.date(2011, 1, 1)   # ~15 years (Angel gives as far back as it has)
CHUNK = 1900   # API allows ~2000 days of daily candles per call


def candles(api, token, frm, to):
    out = []
    a = frm
    while a <= to:
        b = min(to, a + dt.timedelta(days=CHUNK))
        body = {'exchange': 'NSE', 'symboltoken': token, 'interval': 'ONE_DAY',
                'fromdate': a.strftime('%Y-%m-%d 09:00'), 'todate': b.strftime('%Y-%m-%d 15:30')}
        r = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', body)
        for c in r.get('data') or []:
            out.append([c[0][:10], round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), int(c[5] or 0)])
        time.sleep(0.4)
        a = b + dt.timedelta(days=1)
    return out


def main():
    backfill = bool(os.environ.get('BACKFILL'))
    today = dt.datetime.now(IST).date()
    api = Angel()
    api.login()
    names, _, spot_tok = load_master()[:3]
    os.makedirs(PX_DIR, exist_ok=True)
    done = 0
    for n in names:
        tok = spot_tok.get(n)
        if not tok:
            continue
        path = os.path.join(PX_DIR, safe(n) + '.json')
        old = []
        if os.path.exists(path) and not backfill:
            with open(path) as f:
                old = json.load(f)['d']
        frm = START if (backfill or not old) else today - dt.timedelta(days=10)
        new = candles(api, tok, frm, today)
        if not new:
            print('no candles for', n); continue
        merged = {r[0]: r for r in old}
        merged.update({r[0]: r for r in new})
        rows = [merged[k] for k in sorted(merged)]
        if DRY_RUN:
            print('DRY', n, len(rows), rows[0][0], rows[-1]); continue
        with open(path, 'w') as f:
            json.dump({'symbol': n, 'd': rows}, f, separators=(',', ':'))
        done += 1
    print('price files', done)


if __name__ == '__main__':
    main()
