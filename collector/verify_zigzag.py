"""Check the Zigzag scanner's data and maths.

1) Prices: every script's last 20 daily candles in docs/data/px are compared with
   Yahoo Finance (<SYMBOL>.NS), a second, independent source.
2) Maths: the zigzag / hedge count of the page is recomputed here in Python, a second
   independent copy of the rule, for a few scripts, day by day, and once more on the
   Yahoo candles to show how much the source changes the result.
Prints a report (also to the GitHub job summary). Changes no data.
Env: VERIFY_SHOW = comma separated scripts to print day by day (default DATAPATTNS).
"""
import datetime as dt
import json
import os
import time
from urllib.parse import quote

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TOL = 0.15          # % difference still counted as the same price (rounding, tick size)
DAYS = 20
SHOW = [s.strip().upper() for s in os.environ.get('VERIFY_SHOW', 'DATAPATTNS').split(',') if s.strip()]
INDEX = {'NIFTY': '^NSEI', 'BANKNIFTY': '^NSEBANK', 'FINNIFTY': 'NIFTY_FIN_SERVICE.NS', 'MIDCPNIFTY': 'NIFTY_MID_SELECT.NS'}
S = requests.Session()
S.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'})


def yahoo(sym):
    t = INDEX.get(sym, sym + '.NS')
    for host in ('query1', 'query2'):
        try:
            r = S.get('https://%s.finance.yahoo.com/v8/finance/chart/%s' % (host, quote(t)),
                      params={'range': '3mo', 'interval': '1d'}, timeout=20)
            if r.status_code != 200:
                continue
            res = r.json()['chart']['result'][0]
            q = res['indicators']['quote'][0]
            out = {}
            for i, ts in enumerate(res['timestamp']):
                o, h, l, c = (q[k][i] for k in ('open', 'high', 'low', 'close'))
                if None not in (o, h, l, c):
                    out[dt.datetime.fromtimestamp(ts, IST).date().isoformat()] = (o, h, l, c)
            return out
        except Exception:
            continue
    return None


def day_path(o, h, l, c, hourly=None):
    """same as dayPath() in zigzag.html"""
    if hourly and len(hourly) >= 3:
        pts = [o] + hourly + [c]
        hi, lo = max(pts), min(pts)
        if h > hi:
            pts.insert(pts.index(hi) + 1, h)
        if l < lo:
            pts.insert(pts.index(min(pts)) + 1, l)
        return pts, 'hourly'
    return ([o, l, h, c] if c >= o else [o, h, l, c]), 'OHLC'


def replay(rows, step=1.5, hours=None):
    """same as replay() in zigzag.html: rows = [[date,o,h,l,c],...]"""
    import math
    lg = math.log(1 + step / 100)
    rung = lambda n: math.exp(n * lg)          # fixed ladder of hedge prices, as on the page
    k, dirn, days = round(math.log(rows[0][4]) / lg), 0, []
    for i in range(1, len(rows)):
        d, o, h, l, c = rows[i][:5]
        pts, src = day_path(o, h, l, c, (hours or {}).get(d))
        hd = zz = 0
        marks = []
        for x in [rows[i - 1][4]] + pts:
            while True:
                if x >= rung(k + 1):
                    k += 1; m = 1
                elif x <= rung(k - 1):
                    k -= 1; m = -1
                else:
                    break
                hd += 1
                if dirn and m != dirn:
                    zz += 1
                dirn = m
                marks.append(('▲' if m > 0 else '▼') + '%.2f' % rung(k))
        days.append({'d': d, 'o': o, 'h': h, 'l': l, 'c': c, 'pc': rows[i - 1][4], 'hd': hd, 'zz': zz,
                     'src': src, 'pts': pts, 'marks': marks})
    return days


def main():
    zz = json.load(open(os.path.join(DATA, 'zigzag.json')))
    rows = {r['s']: r for r in zz['rows']}
    lines = ['## Zigzag check · data built %s · last day %s · %d scripts' % (zz['built'], zz['last'], len(rows)), '']
    stale = [s for s, r in rows.items() if r['d'][-1][0] < zz['last']]
    lines.append('Scripts whose last candle is older than %s: %d %s' % (zz['last'], len(stale), ', '.join(sorted(stale)[:20])))

    # ---- 1) prices vs Yahoo
    checked = cells = same = 0
    miss_days, bad, noy = [], [], []
    yd = {}
    for s, r in sorted(rows.items()):
        y = yahoo(s)
        time.sleep(0.25)
        if not y:
            noy.append(s); continue
        yd[s] = y
        checked += 1
        ours = {x[0]: x for x in r['d'][-DAYS:]}
        ydays = [d for d in sorted(y) if r['d'][-DAYS][0] <= d <= r['d'][-1][0]]
        for d in ydays:
            if d not in ours:
                miss_days.append((s, d))
        for d, x in ours.items():
            if d not in y:
                continue
            for k, name in ((1, 'open'), (2, 'high'), (3, 'low'), (4, 'close')):
                cells += 1
                diff = abs(x[k] / y[d][k - 1] - 1) * 100
                if diff <= TOL:
                    same += 1
                else:
                    bad.append((diff, s, d, name, x[k], round(y[d][k - 1], 2)))
    lines += ['', '### 1) Prices vs Yahoo Finance (last %d days, tolerance %.2f %%)' % (DAYS, TOL),
              'Scripts compared: %d of %d (Yahoo had no data for %d: %s)' % (checked, len(rows), len(noy), ', '.join(noy[:15])),
              'Price cells (open/high/low/close) equal: %d of %d = %.2f %%' % (same, cells, 100 * same / max(cells, 1)),
              'Trading days missing in our data: %d %s' % (len(miss_days), ', '.join('%s %s' % m for m in miss_days[:15]))]
    by_field = {}
    for b in bad:
        by_field[b[3]] = by_field.get(b[3], 0) + 1
    lines.append('Differences by field: %s' % (by_field or 'none'))
    for b in sorted(bad, reverse=True)[:25]:
        lines.append('  %s %s %s: ours %s, Yahoo %s (%.2f %%)' % (b[1], b[2], b[3], b[4], b[5], b[0]))

    # ---- 2) maths
    lines += ['', '### 2) Zigzag recomputed (step 1.5 %, last 5 days)']
    for s in SHOW:
        r = rows.get(s)
        if not r:
            lines.append('%s: not in zigzag.json' % s); continue
        hours = {}
        for t, v in r.get('h', []):
            hours.setdefault(t[:10], []).append(v)
        days = replay(r['d'], 1.5, hours)
        w, w20 = days[-5:], days[-20:]
        lines.append('**%s** · zigzag 5D %d · hedges 5D %d · zigzag/day 20D %.2f · days with zigzag %d/20' % (
            s, sum(x['zz'] for x in w), sum(x['hd'] for x in w), sum(x['zz'] for x in w20) / len(w20), sum(1 for x in w20 if x['zz'])))
        for x in w:
            lines.append('  %s  prev close %.2f  O %.2f H %.2f L %.2f C %.2f  path(%s)  hedges %d zigzag %d  %s' % (
                x['d'], x['pc'], x['o'], x['h'], x['l'], x['c'], x['src'], x['hd'], x['zz'], ' '.join(x['marks'])))
        y = yd.get(s)
        if y:
            ours = {x[0] for x in r['d']}
            yrows = [[d] + [round(v, 2) for v in y[d]] for d in sorted(y) if d in ours][-len(r['d']):]
            ydays = replay(yrows, 1.5)
            lines.append('  same rule on Yahoo candles (OHLC only): zigzag 5D %d · hedges 5D %d' % (
                sum(x['zz'] for x in ydays[-5:]), sum(x['hd'] for x in ydays[-5:])))
    # which hedge step / window gives the numbers a user saw on the page (VERIFY_MATCH="S:zz:hd:zzd20:days;...")
    want = os.environ.get('VERIFY_MATCH', '')
    if want:
        lines += ['', '### 3) Settings that reproduce the page numbers']
        for item in want.split(';'):
            s, zz_, hd_, z20_, dd_ = item.split(':')
            r = rows.get(s)
            if not r:
                continue
            hours = {}
            for t, v in r.get('h', []):
                hours.setdefault(t[:10], []).append(v)
            hits = []
            for k in range(3, 41):
                step = k / 10
                days = replay(r['d'], step, hours)
                w20 = days[-20:]
                z20 = sum(x['zz'] for x in w20) / len(w20)
                dd = sum(1 for x in w20 if x['zz'])
                for n in (1, 2, 5, 10, 20):
                    w = days[-n:]
                    if (sum(x['zz'] for x in w), sum(x['hd'] for x in w), dd) == (int(zz_), int(hd_), int(dd_)) and abs(z20 - float(z20_)) < 0.006:
                        hits.append('step %.1f %%, %dD' % (step, n))
            lines.append('%s %s/%s/%s/%s: %s' % (s, zz_, hd_, z20_, dd_, ', '.join(hits) or 'no match'))
            if not hits:
                full = [x for x in json.load(open(os.path.join(DATA, 'px', s.replace('&', '_') + '.json')))['d'] if x[4]]
                for d_cut in range(1, 6):
                    # the 41 candles zigzag.json held d_cut days ago (the replay starts at the first one)
                    days = replay(full[-41 - d_cut:-d_cut], 1.5, hours)
                    w20 = days[-20:]
                    lines.append('   at 1.5 %% as built %d day(s) ago (41-candle window): 5D zz %d hd %d, 20D %.2f, days %d' % (
                        d_cut, sum(x['zz'] for x in days[-5:]), sum(x['hd'] for x in days[-5:]),
                        sum(x['zz'] for x in w20) / len(w20), sum(1 for x in w20 if x['zz'])))
    # whole-list agreement of the zigzag count between our candles and Yahoo candles
    agree = tot = 0
    for s, r in rows.items():
        y = yd.get(s)
        if not y:
            continue
        ours = {x[0] for x in r['d']}
        yrows = [[d] + [round(v, 2) for v in y[d]] for d in sorted(y) if d in ours]
        if len(yrows) < 10 or yrows[-1][0] != r['d'][-1][0]:
            continue
        a = sum(x['zz'] for x in replay(r['d'][-len(yrows):], 1.5)[-5:])
        b = sum(x['zz'] for x in replay(yrows, 1.5)[-5:])
        tot += 1
        agree += a == b
    lines.append('')
    lines.append('Zigzag 5D (OHLC) equal on our candles and Yahoo candles: %d of %d scripts' % (agree, tot))
    txt = '\n'.join(lines)
    print(txt)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(txt + '\n')


if __name__ == '__main__':
    main()
