"""5-minute candles of the last 5 trading days of every F&O stock, for the look-back of the Trade Planner page:
"what would have happened to this plan on that day?".

planner_days.json in the private bucket 'owner' (no page has a right to it: admin only), {day: {symbol: [numbers]}}.
build_planner.py puts it in planner.json. The numbers are paise, 72 candles 09:15 ... 15:10 (normal trading in F&O shares
stops at 15:15 since August 2026); each candle = open - close before, high - upper body, lower body - low, close - open.
The first "close before" is 0.

  python collector/planner_days.py [--dry]     --dry: saves nothing, prints how the 9:30 breakout did (totals only)

Runs after the market closes (Trade Planner results): Angel gives only about 20 of these calls a minute.
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FILE = 'planner_days.json'
DAYS, BARS, GAPS = 5, 72, 6           # days kept, candles a day, most candles without a trade
MINUTES = 30                          # give up after this; the next run gets the rest


def pack(rows):
    """Angel candles of one day -> numbers; None when too many are missing"""
    c = {(int(r[0][11:13]) * 60 + int(r[0][14:16]) - 555) // 5: [round(100 * v) for v in r[1:5]] for r in rows}
    if 0 not in c or sum(i in c for i in range(BARS)) < BARS - GAPS:
        return None
    out, p = [], 0
    for i in range(BARS):
        o, h, l, k = c.get(i) or [p] * 4        # no trade in these 5 minutes: the price stayed
        h, l = max(o, h, k), min(o, l, k)
        out += [o - p, h - max(o, k), min(o, k) - l, k - o]
        p = k
    return out


def unpack(v):
    """-> [[open, high, low, close]] in rupees"""
    out, p = [], 0
    for i in range(0, len(v), 4):
        o = p + v[i]
        k = o + v[i + 3]
        out.append([o / 100, (max(o, k) + v[i + 1]) / 100, (min(o, k) - v[i + 2]) / 100, k / 100])
        p = k
    return out


def split_days(rows, now):
    """candles -> {day: numbers}; the running day is left out until normal trading has ended"""
    by = {}
    for r in rows:
        by.setdefault(r[0][:10], []).append(r)
    if now.hour * 60 + now.minute < 15 * 60 + 20:
        by.pop(now.date().isoformat(), None)
    return {d: pack(v) for d, v in by.items()}


def fetch(old, now):
    from fetch_iv import Angel, load_master
    import bse
    api = Angel()
    api.login()
    spot, fo = load_master()[2], set(bse.fo_names())
    stocks = sorted((s, t) for s, t in spot.items() if t and s in fo and not t.startswith('999'))
    t0, gap = time.time(), 2.0

    def candles(token, a):
        nonlocal gap
        for i in range(5):
            api.pace('candle', gap)
            r = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
                'exchange': 'NSE', 'symboltoken': token, 'interval': 'FIVE_MINUTE',
                'fromdate': a + ' 09:15', 'todate': now.strftime('%Y-%m-%d 15:30')}, tries=1)
            if r.get('status') and r.get('data'):
                gap = max(1.5, gap * 0.95)
                return split_days(r['data'], now)
            gap = min(4, gap * 1.2)
            time.sleep(2 + 2 * i)
        return {}

    first = (now.date() - dt.timedelta(days=14)).isoformat()
    days = sorted(candles(spot['RELIANCE'], first))[-DAYS:]
    if not days:
        raise SystemExit('trade planner results: no candles from Angel, the old file is kept')
    new = {d: dict(old.get(d) or {}) for d in days}
    for s, t in stocks:
        miss = [d for d in days if s not in new[d]]
        if not miss:
            continue
        if time.time() - t0 > MINUTES * 60:
            print('trade planner results: time is up, the next run gets the rest')
            break
        for d, v in candles(t, miss[0]).items():
            if v and d in new:
                new[d][s] = v
    print('trade planner results:', ', '.join('%s: %d stocks' % (d, len(v)) for d, v in new.items()), '%d s' % (time.time() - t0))
    return new


def report(new):
    """the 9:30 breakout with the rule and the program of tools/backtest_orb.py"""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
    import numpy as np
    import backtest_orb as bt
    for d, q in new.items():
        x = np.array([unpack(v) for v in q.values()])
        if not len(x):
            continue
        day, side, i, px, H, L = bt.trades(x, 'touch')
        sl = np.where(side > 0, L, H)
        out, code = bt.run(x, day, side, i, px, sl, px + side * 2 * abs(px - sl))
        p = 100 * side * (out / px - 1) - bt.COST
        print('%s: %d trades, target %d, stop loss %d, 3:15 %d, in profit %d, average after charges %+.3f%%' % (
            d, len(p), (code == 1).sum(), (code == -1).sum(), (code == 0).sum(), (p > 0).sum(), p.mean()))


def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    if '--dry' in sys.argv:
        return report(fetch({}, now))
    from paper_calls import storage
    b = storage()
    if not b:
        print('trade planner results: no Supabase secrets, skipped')
        return
    new = fetch(load(b), now)
    b.upload(FILE, json.dumps(new, separators=(',', ':')).encode(),
             {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})


def load(b):
    """the stored days; {} before the first run"""
    if FILE not in [f['name'] for f in b.list('', {'search': FILE})]:
        return {}
    return json.loads(b.download(FILE))


if __name__ == '__main__':
    sys.exit(main())
