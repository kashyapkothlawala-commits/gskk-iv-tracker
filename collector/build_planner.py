"""Trade Planner page (docs/planner.html): the numbers it needs for every F&O stock.

planner.json in the private bucket 'owner' (the admin, and members with the "Trade Planner" tick, supabase/setup.sql part 11):
  q[script] = {c: last close, a: usual day range in % (mean true range of 14 days), n: lot size, r: result within 7 days}
  d[day] = {p: trading day before, q: {script: {c, a, r: as known at the close of p, k: candles (planner_days.py)}}}
           the last 5 days: the page plans with the numbers of p and shows what happened on that day
Runs in the daily run and after a change (Build Trade Planner). The opening ranges are in orb.json (collector/orb.py).
The page itself works out quantity, cost and odds; the odds were checked with tools/backtest_orb.py.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import DATA, load_json, load_px, load_results  # noqa: E402
from build_trapcheck import INDEXES, clean  # noqa: E402

ATR = 14


def usual_range(rows):
    """mean true range of the last 14 days in % of the close"""
    tr = [100 * (max(r[2], p[4]) - min(r[3], p[4])) / r[4] for p, r in zip(rows, rows[1:])][-ATR:]
    return sum(tr) / len(tr) if len(tr) == ATR else None


def build(px, exd, results, lots, today):
    asof = max(r[-1][0] for r in px.values())
    out = {}
    for s, rows in sorted(px.items()):
        lot = (lots.get(s) or {}).get('lot')
        if s in INDEXES or rows[-1][0] != asof or not lot:      # tested on stocks only; no lot = left F&O
            continue
        x = clean(rows[-60:], exd.get(s, ()))
        a = usual_range(x)
        if not a:
            continue
        o = {'c': round(float(x[-1][4]), 2), 'a': round(float(a), 2), 'n': lot}
        nxt = [d for d, _ in results.get(s, []) if d >= today]
        if nxt and (nxt[0] - today).days <= 7:
            o['r'] = nxt[0].isoformat()
        out[s] = o
    return {'asof': asof, 'q': out}


def look_back(px, exd, results, days):
    out = {}
    for day, k in sorted(days.items()):
        q, prev = {}, None
        for s, v in k.items():
            rows = [r for r in px.get(s, ()) if r[0] < day]
            if len(rows) < 30:
                continue
            x = clean(rows[-60:], exd.get(s, ()))
            a, c = usual_range(x), float(x[-1][4])
            if not a or abs(v[0] / 100 / c - 1) > 0.2:           # split or bonus on that day
                continue
            q[s] = {'c': round(c, 2), 'a': round(float(a), 2), 'k': v}
            prev = max(prev or '', x[-1][0])
            d0 = dt.date.fromisoformat(day)
            nxt = [d for d, _ in results.get(s, []) if d >= d0]
            if nxt and (nxt[0] - d0).days <= 7:
                q[s]['r'] = nxt[0].isoformat()
        q = {s: v for s, v in q.items() if px[s] and max(r[0] for r in px[s] if r[0] < day) == prev}
        if q:
            out[day] = {'p': prev, 'q': q}
    return out


def main():
    from build_timecycle import load_breaks
    from paper_calls import storage
    import planner_days
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    exd = {}
    for s, d in load_breaks():
        exd.setdefault(s, set()).add(d)
    lots = load_json(os.path.join(DATA, 'contracts.json')).get('c') or {}
    t = build(load_px(), exd, load_results(today), lots, today)
    b = storage()
    if not b:
        print('trade planner: no Supabase secrets, skipped')
        return
    if len(t['q']) < 100:
        raise SystemExit('trade planner: only %d scripts, the old file is kept' % len(t['q']))
    try:
        t['d'] = look_back(load_px(), exd, load_results(today), planner_days.load(b))
    except Exception as e:  # noqa: BLE001        # the page works without it
        print('::warning::trade planner: no look-back:', type(e).__name__, e)
    b.upload('planner.json', json.dumps(t, separators=(',', ':')).encode(),
             {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('trade planner: %d scripts, %s, look-back:' % (len(t['q']), t['asof']), {d: len(v['q']) for d, v in t.get('d', {}).items()})


if __name__ == '__main__':
    sys.exit(main())
