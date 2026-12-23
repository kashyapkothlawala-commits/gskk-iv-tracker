"""Daily OHLC of every F&O script (and NIFTY/BANKNIFTY) from Angel One historical candles.

Normal run (after market close): refreshes the last 10 days.
BACKFILL=1: downloads everything from 2016-01-01 (first time only).
Writes docs/data/px/<SYMBOL>.json  {"symbol":..., "d":[[date,o,h,l,c,volume],...]}
"""
import datetime as dt, json, os, time
from build_analytics import rescale, split_adjust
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


def merge(old, new):
    """saved candles + the ones just downloaded. After a split / bonus the older prices are put in new shares
    (whether Angel already adjusted its history or not), so no page sees a false 50 % or 95 % fall."""
    new = split_adjust(new)
    fresh = {r[0]: r for r in new}
    both = [r for r in old if r[0] in fresh and r[4] and fresh[r[0]][4]]
    if both:                       # the same day, saved earlier in old shares
        k = both[0][4] / fresh[both[0][0]][4]
        if not 0.93 < k < 1.07:     # also a small bonus (1:3, 1:4, 1:5)
            print('split / bonus: saved prices divided by %.4g' % k)
            old = [rescale(r, k) for r in old]
    out = {r[0]: r for r in old}
    out.update(fresh)
    return [out[d] for d in sorted(out)]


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
        # normally the last 10 days; a script that left F&O and came back gets the whole gap since its last saved day
        last = dt.date.fromisoformat(old[-1][0][:10]) if old else None
        frm = START if (backfill or not old) else min(today - dt.timedelta(days=10), last - dt.timedelta(days=5))
        new = candles(api, tok, frm, today)
        if not new:
            print('no candles for', n); continue
        rows = merge(old, new)
        if DRY_RUN:
            print('DRY', n, len(rows), rows[0][0], rows[-1]); continue
        with open(path, 'w') as f:
            json.dump({'symbol': n, 'd': rows}, f, separators=(',', ':'))
        done += 1
    print('price files', done)


if __name__ == '__main__':
    main()
