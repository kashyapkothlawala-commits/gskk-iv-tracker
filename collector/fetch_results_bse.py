"""Result dates from BSE for F&O scripts: forthcoming board meetings + results already filed.

Some companies announce the result date only on BSE, so this is merged with the NSE dates
(data/results_online.csv) by build_analytics.py, and both are used to verify each date.
Writes data/results_bse.csv (symbol,date,purpose,code,kind) where kind = meeting (forthcoming) or filed.
First run (or BACKFILL=1): last 200 days of filed results. Later runs: last 15 days.
"""
import csv, datetime as dt, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bse  # noqa: E402
from fetch_result_times import NOISE, add_times  # noqa: E402

OUT = os.path.join(bse.ROOT, 'data', 'results_bse.csv')


def main():
    s = bse.session()
    m = bse.refresh_map(s)
    c2s = bse.code_to_symbol(m)
    id2s = {r['bse_id'].upper(): sym for sym, r in m.items() if r.get('bse_id')}
    rows = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            for r in csv.DictReader(f):
                rows[(r['symbol'], r['date'])] = r
    today = dt.date.today()
    # a forthcoming meeting that moved: drop the old future 'meeting' rows, BSE's list is the truth for the future
    fresh = bse.forthcoming(s)
    if fresh:
        rows = {k: r for k, r in rows.items() if not (r['kind'] == 'meeting' and r['date'] >= today.isoformat())}
    for code, sid, d in fresh:
        sym = c2s.get(code) or id2s.get(sid)
        if sym:
            rows[(sym, d.isoformat())] = {'symbol': sym, 'date': d.isoformat(), 'purpose': 'Results (BSE board meeting)', 'code': code, 'kind': 'meeting'}
    days = 200 if not os.path.exists(OUT) or os.environ.get('BACKFILL') else 15
    a = today - dt.timedelta(days=days)
    n_filed, times = 0, []
    while a <= today:
        b = min(a + dt.timedelta(days=6), today)
        for x in bse.announcements(s, a, b):
            sym = c2s.get(x['code'])
            if not sym or not x['time']:
                continue
            d = x['time'].date()
            if not any(w in x['head'].lower() for w in NOISE):
                times.append((sym, x['time'], 'BSE'))     # time of the filing, for the gap scanner
            # the same result is often filed more than once (statement, press release, newspaper): keep the first day
            if any(r['symbol'] == sym and 0 <= (d - dt.date.fromisoformat(r['date'])).days <= 5 and r['kind'] == 'filed' for r in rows.values()):
                continue
            rows[(sym, d.isoformat())] = {'symbol': sym, 'date': d.isoformat(), 'purpose': x['head'][:80], 'code': x['code'], 'kind': 'filed'}
            n_filed += 1
        a = b + dt.timedelta(days=1)
    with open(OUT, 'w', newline='') as f:
        w = csv.DictWriter(f, ['symbol', 'date', 'purpose', 'code', 'kind'])
        w.writeheader()
        for k in sorted(rows):
            w.writerow(rows[k])
    add_times(times)
    print('bse results: %d rows, %d forthcoming, %d new filed' % (len(rows), len(fresh), n_filed))
    if not rows:
        raise SystemExit('BSE gave no data')


if __name__ == '__main__':
    main()
