"""IV vs actual movement -> docs/data/ivmove.json (page ivmove.html)

Are the options of a script expensive or cheap for the way the stock really moves?

  IV's estimate   = IV x 1.596 / sqrt(252), about IV / 10: the high-low range per day the IV assumes, in %
                    (average range of a random walk = 1.596 standard deviations)
  actual movement = average true range % of the last 20 / 60 trading days, the same number as the Movement
                    page and the MOVEMENT sheet. The result day and the day after it are left out, because
                    one result jump would make the stock look busier than it is.
  ratio           = IV's estimate / actual movement

Tags:
  EXP    ratio 1.3 or more on the 20-day movement
  CHEAP  ratio 0.9 or less on 20 days and 1.0 or less on 60 days
  BURST  ratio 0.9 or less on 20 days only: a few big days, over 60 days the IV is not low
  RES    a result within the next 10 trading days: the IV is high for a reason, no verdict
  CHECK  F&O ban, no liquid strike, a 50 % IV jump in a day or no fresh IV: no verdict
  OK     everything else

The limits were set on the Excel history (Jan 2022 - Nov 2026, 156,000 script-days without a result in the
next 10 days). Every run measures the same rules again on all saved data: how often the movement of the next
10 trading days stayed below the IV's estimate. That is not the win % of a trade.
All numbers are past statistics, not a prediction or advice.
"""
import bisect
import datetime as dt
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import DATA, IST, dump, load_iv, load_json, load_px, load_results, load_sectors, r2, true_range  # noqa: E402
from build_signals import clean_daily, load_ban  # noqa: E402
from build_traps import trading_days  # noqa: E402

RANGE = 1.596 / math.sqrt(252)
EXP, CHEAP, CHEAP60 = 1.3, 0.9, 1.0
AHEAD = 10            # trading days checked after a reading, and the result look-ahead
CHART = 60            # days in the chart (dates are shared by all scripts: 'days')
YEAR = 250
JUMP = 1.5            # IV this many times the day before
RECENT = 500          # "last 2 years" of the check, trading days


def tag(r20, r60):
    if r20 >= EXP:
        return 'EXP'
    if r20 <= CHEAP:
        return 'CHEAP' if r60 is not None and r60 <= CHEAP60 else 'BURST'
    return 'OK'


class Rolling:
    """averages of any stretch of a list with gaps, from running totals"""
    def __init__(self, vals):
        self.s, self.n = [0.0], [0]
        for v in vals:
            self.s.append(self.s[-1] + (v or 0))
            self.n.append(self.n[-1] + (v is not None))

    def avg(self, a, b, need):
        """average of vals[a:b]"""
        a, b = max(0, a), min(len(self.n) - 1, b)
        k = self.n[b] - self.n[a] if b > a else 0
        return (self.s[b] - self.s[a]) / k if k >= need else None


def movement_days(rows, res):
    """[date], [true range %], [is it a result day or the day after]"""
    days = [r[0] for r in rows]
    rng = []
    for i, r in enumerate(rows):
        x = true_range(r[2], r[3], r[4], rows[i - 1][4] if i else None)
        rng.append(x if x is not None and 0.05 < x < 40 else None)     # outside = a bad candle
    hot = set()
    for d in res:
        i = bisect.bisect_left(days, d.isoformat())
        if i < len(days):
            hot.update((i, i + 1))
    return days, rng, [i in hot for i in range(len(days))]


def script(rows, daily, res):
    """ratio history of one script, the check of the past and the numbers of the last candle"""
    days, rng, hot = movement_days(rows, res)
    calm = Rolling([None if h else x for x, h in zip(rng, hot)])
    every = Rolling(rng)
    past = []        # (day index, ratio, tag, did the next 10 days stay below the estimate)
    before = None
    for i, d in enumerate(days):
        iv, prev = daily.get(d), before
        before = iv or before
        if iv and prev and iv / prev >= JUMP:       # most likely a bad reading
            continue
        a20 = calm.avg(i - 19, i + 1, 14)
        if not iv or not a20:
            continue
        a60 = calm.avg(i - 59, i + 1, 40)
        est = iv * RANGE
        ok = None
        if i + AHEAD < len(days) and not any(hot[i + 1:i + 1 + AHEAD]):
            nxt = every.avg(i + 1, i + 1 + AHEAD, 8)
            ok = None if nxt is None else nxt < est
        past.append((i, est / a20, tag(est / a20, est / a60 if a60 else None), ok))
    n = len(days)
    return {'days': days, 'rng': rng, 'hot': hot, 'past': past, 'a5': calm.avg(n - 5, n, 3),
            'a20': calm.avg(n - 20, n, 14), 'a60': calm.avg(n - 60, n, 40)}


def next_result(sym, results, expected, today):
    """(date, expected?) of the next result; NSE / BSE dates first, else last year's date + 1 year"""
    nxt = [d for d, _ in results.get(sym, []) if d >= today]
    return (nxt[0], 0) if nxt else (expected[sym], 1) if sym in expected else (None, 0)


def main():
    now = dt.datetime.now(IST)
    today = now.date()
    iv, px = load_iv(), load_px()
    if not px:
        print('IV vs movement: no price data yet'); return
    tdays = trading_days(px, iv, today)
    results, sectors = load_results(today), load_sectors()
    ban, _ = load_ban()
    path = os.path.join(DATA, 'old', 'vol.json')
    old = load_json(path) if os.path.exists(path) else {}
    path = os.path.join(DATA, 'results.json')
    expected = {r['s']: dt.date.fromisoformat(r['d']) for r in load_json(path)['upcoming'] if r.get('exp')} \
        if os.path.exists(path) else {}
    expected = {s: d for s, d in expected.items() if d >= today}

    rows, latest = [], ''
    check = {}                 # tag -> [cases, right, cases of the last 2 years, right]
    cal = [r[0] for r in px.get('NIFTY') or max(px.values(), key=len)]
    cut, shown = cal[-RECENT:][0], cal[-CHART:]
    for sym in sorted(set(iv) & set(px)):
        if sym == 'INDIAVIX':
            continue
        live, _, illiquid = clean_daily(iv[sym]['raw'])
        daily = {**old.get(sym, {}), **live}          # the site's own closing IV first, the old Excel fills the gaps
        if not live:
            continue
        m = script(px[sym], daily, [d for d, _ in results.get(sym, [])])
        for i, _, t, ok in m['past']:
            if ok is None:
                continue
            for k in (t, 'ALL'):
                c = check.setdefault(k, [0, 0, 0, 0])
                c[0] += 1
                c[1] += ok
                if m['days'][i] >= cut:
                    c[2] += 1
                    c[3] += ok
        ivd = max(live)
        if not m['a20'] or (today - dt.date.fromisoformat(ivd)).days > 7:
            continue
        cur, est = live[ivd], live[ivd] * RANGE
        latest = max(latest, ivd)
        r20, r60 = est / m['a20'], est / m['a60'] if m['a60'] else None
        before = [live[d] for d in sorted(live) if d < ivd][-1:]
        res, guess = next_result(sym, results, expected, today)
        resd = sum(1 for d in tdays if today < d <= res) if res else None
        year = [p for p in m['past'] if p[0] >= len(m['days']) - YEAR and m['days'][p[0]] < ivd]
        seen = [p[3] for p in year if p[3] is not None]
        # chart: the movement of each day next to what the IV of the evening before assumed
        chart, at = [], {d: i for i, d in enumerate(m['days'])}
        for d in shown:
            i = at.get(d, 0)
            e = daily.get(m['days'][i - 1]) if i else None
            chart.append([r2(m['rng'][i]), r2(e * RANGE) if e else None, 1 if m['hot'][i] else 0] if i else None)
        spot = iv[sym]['raw'].get('px') or []
        rows.append({
            's': sym, 'sec': sectors.get(sym, ''), 'd': ivd, 'px': spot[-1][1] if spot else px[sym][-1][4], 'iv': cur, 'est': r2(est),
            'a5': r2(m['a5']), 'a20': r2(m['a20']), 'a60': r2(m['a60']), 'r': r2(r20), 'r60': r2(r60),
            'us': r2(st.median(p[1] for p in year)) if len(year) >= 100 else None,
            'ok': round(100 * sum(seen) / len(seen)) if len(seen) >= 60 else None, 'n': len(seen),
            'res': res.isoformat() if res else None, 'resx': guess, 'resd': resd,
            'why': 'ban' if sym in ban else 'nl' if illiquid else 'jump' if before and cur / before[0] >= JUMP else '',
            't': tag(r20, r60), 'h': chart})
    for r in rows:
        if r['d'] < latest and not r['why']:
            r['why'] = 'old'
        if r['resd'] is not None and r['resd'] <= AHEAD:
            r['t'] = 'RES'
        if r['why']:
            r['t'] = 'CHECK'
    dump('ivmove.json', {'t': now.strftime('%Y-%m-%d %H:%M'), 'asof': latest, 'cut': cut, 'days': shown,
                         'chk': check, 'rows': rows})
    n = {}
    for r in rows:
        n[r['t']] = n.get(r['t'], 0) + 1
    print('IV vs movement: %d scripts %s' % (len(rows), n))
    for k, c in sorted(check.items()):
        print('  %-5s next %d days below the estimate: %.1f%% of %d, last 2 years %.1f%% of %d' % (
            k, AHEAD, 100 * c[1] / c[0], c[0], 100 * c[3] / c[2] if c[2] else 0, c[2]))


if __name__ == '__main__':
    main()
