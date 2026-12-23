"""Daily OHLC of every F&O script (and NIFTY/BANKNIFTY) from Angel One historical candles.

Normal run (after market close): refreshes the last 10 days, and downloads again any part that is missing
(a part that failed once would otherwise leave a hole of years in the history).
BACKFILL=1: downloads everything from 2016-01-01 (first time only).
Writes docs/data/px/<SYMBOL>.json  {"symbol":..., "d":[[date,o,h,l,c,volume],...]}
"""
import datetime as dt, json, os, time
from build_analytics import rescale, split_adjust
from fetch_iv import Angel, load_master, safe, IST, ROOT, DRY_RUN

PX_DIR = os.path.join(ROOT, 'docs', 'data', 'px')
START = dt.date(2011, 1, 1)   # ~15 years (Angel gives as far back as it has)
CHUNK = 1900   # API allows ~2000 days of daily candles per call
HOLE = 12      # longest normal gap between two candles, in calendar days


def candles(api, token, frm, to):
    out = []
    a = frm
    while a <= to:
        b = min(to, a + dt.timedelta(days=CHUNK))
        body = {'exchange': 'NSE', 'symboltoken': token, 'interval': 'ONE_DAY',
                'fromdate': a.strftime('%Y-%m-%d 09:00'), 'todate': b.strftime('%Y-%m-%d 15:30')}
        for i in range(3):
            r = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', body)
            if r.get('status'):
                break
            time.sleep(2 * (i + 1))
        else:
            print('part not downloaded: token', token, a, b, str(r.get('message'))[:80])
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


def holes(rows):
    """[(from, to)] missing parts: more than HOLE days between two candles, or a history that starts exactly where a
    download part starts (the parts before it failed). Real trading stops are asked for again too; that changes nothing."""
    day = lambda r: dt.date.fromisoformat(r[0])
    out = [(day(a), day(b)) for a, b in zip(rows, rows[1:]) if (day(b) - day(a)).days > HOLE]
    first, a = day(rows[0]), START + dt.timedelta(days=CHUNK + 1)
    while a <= first:
        if (first - a).days <= 7:
            out.append((START, first))
        a += dt.timedelta(days=CHUNK + 1)
    return out


def repair(api, token, rows, name):
    for a, b in holes(rows):
        new = candles(api, token, a, b)      # both ends are in it, so merge() can put them in the same shares
        have = {r[0] for r in rows}
        more = sum(r[0] not in have for r in new)
        if more:
            print('missing prices added:', name, a, b, more, 'days')
            rows = merge(rows, new)
    return rows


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
        rows = repair(api, tok, merge(old, new), n)
        if DRY_RUN:
            print('DRY', n, len(rows), rows[0][0], rows[-1]); continue
        with open(path, 'w') as f:
            json.dump({'symbol': n, 'd': rows}, f, separators=(',', ':'))
        done += 1
    print('price files', done)


if __name__ == '__main__':
    main()
