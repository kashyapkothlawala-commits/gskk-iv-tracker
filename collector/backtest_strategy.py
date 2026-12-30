"""Backtest behind the strategy calls (strategy_calls.py). Prints totals only: the Actions log is public.

  python collector/store.py pull && python collector/backtest_strategy.py

Needs docs/data: sym/ and old/vol.json (IV since Jan 2022) and px/ (daily OHLC).
The site stores no old option prices, so premiums here are Black-Scholes ESTIMATES from the ATM IV (paper_calls.model).
They came out too good: BACKTEST in strategy_calls.py is from tools/backtest_real_prices.py (same rules, NSE's real prices).
 - signal and entry at the close; no entry in the last 4 trading days of a series or on a doubtful IV reading
 - each day: the open, then the worse of High / Low, then the close. A stop hit inside the day is filled half way
   between the stop and the day's worst price; the target is only checked at the open and the close
 - costs as in paper_calls.py; profit / loss in % of the most the trade can lose
 - at most 2 new trades a day per strategy, one open trade per script, none for sellers on a panic day
Settings are chosen on 2022-24 only; 2025-26 is the check. Past results, not a guarantee.
"""
import bisect
import datetime as dt
import math
import os
from collections import defaultdict

import paper_calls as P
import strategy_calls as S
from backtest_paper import GAPS
from build_analytics import DATA, load_iv, load_json, load_px, load_results, next_expiry, true_range
from build_traps import trading_days

PER_DAY = 2


def mean(x):
    return sum(x) / len(x) if x else None


def panel():
    """one record per script-day with everything the rules look at (nothing from after that day)"""
    iv, px = load_iv(old=True), load_px(old=True)
    path = os.path.join(DATA, 'old', 'vol.json')
    old = load_json(path) if os.path.exists(path) else {}
    end = dt.date.fromisoformat(px['NIFTY'][-1][0])
    tdays, res = trading_days(px, iv, end), load_results(end)
    pos = {d: i for i, d in enumerate(tdays)}
    out = []
    for s in sorted((set(iv) | set(old)) & set(px) - {'INDIAVIX'}):
        slots = (iv.get(s) or {}).get('slots') or {}
        cl = {d: v for d, v in list(old.get(s, {}).items()) + list(slots.get('15:25', {}).items()) if v and 3 < v < 250}
        am = {d: v for d, v in slots.get('09:30', {}).items() if v and 3 < v < 250}
        days, rows, rd = sorted(cl), px[s], [d for d, _ in res.get(s, [])]
        at = {r[0]: i for i, r in enumerate(rows)}
        hot = set()
        for d in rd:
            k = bisect.bisect_left(rows, [d.isoformat()])
            hot.update((k, k + 1))
        tr = [true_range(r[2], r[3], r[4], rows[i - 1][4] if i else None) for i, r in enumerate(rows)]
        close = [r[4] for r in rows]
        for i in range(1, len(days)):
            d, cur, prv = days[i], cl[days[i]], cl[days[i - 1]]
            day, j = dt.date.fromisoformat(d), at.get(d)
            if j is None or j < 60 or day not in pos or cur / prv >= 1.5 or days[i - 1] != rows[j - 1][0]:
                continue
            exp = next_expiry(day, tdays)
            left = pos.get(exp, 0) - pos[day]
            if left < 5:
                continue
            roll = next_expiry(dt.date.fromisoformat(days[i - 1]), tdays) != exp
            x = S.look(rows, tr, hot, j, cl, cur)
            if not x:
                continue
            hist = [cl[x] for x in days[max(0, i - 250):i]]
            k = bisect.bisect_left(rd, day)
            nxt = sum(1 for x in tdays[pos[day] + 1:pos[day] + 30] if x <= rd[k]) if k < len(rd) else 99
            quiet = nxt > 10 and not (k and (day - rd[k - 1]).days < 3)
            seg = [r for r in rows[j + 1:j + 11] if dt.date.fromisoformat(r[0]) < exp]
            chain = [rows[j]] + seg
            if not seg or any(abs(b[1] / a[4] - 1) > 0.3 for a, b in zip(chain, chain[1:])):   # split / bonus
                continue
            c = close[j]
            out.append({'s': s, 'd': d, 'i': pos[day], 'iv': cur / 100, 'S': c, 'T': (exp - day).days / 365,
                        'div': None if roll else 100 * (cur / prv - 1), 'rng': 100 * (rows[j][2] - rows[j][3]) / rows[j - 1][4],
                        'ivp': 100 * sum(h < cur for h in hist) / len(hist) if len(hist) >= 150 else None,
                        'nxt': nxt, 'quiet': quiet, **x,
                        'mom5': 100 * (c / close[j - 5] - 1),
                        'ma50': mean(close[j - 49:j + 1]), 'hi20': max(r[2] for r in rows[j - 20:j]), 'lo20': min(r[3] for r in rows[j - 20:j]),
                        'f5': 100 * (close[j + 5] / c - 1) if j + 5 < len(rows) else None,
                        'f10': 100 * (close[j + 10] / c - 1) if j + 10 < len(rows) else None,
                        'seg': [(r, (exp - dt.date.fromisoformat(r[0])).days / 365, cl.get(r[0]), am.get(r[0])) for r in seg]})
    return out


def run(t, code, hold, target, stop):
    """(% of max loss, days held, why) of one trade"""
    s, em = t['S'], t['S'] * t['iv'] * math.sqrt(t['T'])
    g = next((g for lim, g in GAPS if s < lim), 100)
    legs = [(q, cp, round(k / g) * g) for q, cp, k in S.shape(code, s, em)]
    if len({(cp, k) for _, cp, k in legs}) < len(legs):
        return None
    pr = lambda sp, ty, v: [P.model(cp, sp, k, ty, v) for _, cp, k in legs]
    p0 = pr(s, t['T'], t['iv'])
    base = sum(q * p for (q, _, _), p in zip(legs, p0))
    mx, tg, sl = S.levels(code, [[q, cp, k, p] for (q, cp, k), p in zip(legs, p0)], target, stop)
    if mx <= 0:
        return None
    c0, prev = P.cost(p0, s), t['iv']
    val = lambda sp, ty, v: (lambda p: (sum(q * x for (q, _, _), x in zip(legs, p)) - base, P.cost(p, sp)))(pr(sp, ty, v))
    seg = t['seg'][:hold]
    for n, (r, ty, c, o) in enumerate(seg, 1):
        c, o = c / 100 if c else prev, o / 100 if o else prev
        prev = c
        cl_, c1 = val(r[4], ty, c)
        net = c0 + c1
        op = val(r[1], ty, o)[0] - net
        lo = min(val(r[2], ty, (o + c) / 2)[0], val(r[3], ty, (o + c) / 2)[0]) - net
        end = cl_ - net
        if op <= -sl:
            return 100 * op / mx, n, 'S'
        if op >= tg:
            return 100 * op / mx, n, 'T'
        if lo <= -sl:
            return 100 * (lo - sl) / 2 / mx, n, 'S'
        if end >= tg:
            return 100 * end / mx, n, 'T'
    return 100 * end / mx, n, 'E'


def book(rows, code, hold, target, stop, rank, panic=None):
    by, live, out = defaultdict(list), {}, []
    for t in rows:
        by[t['i']].append(t)
    for i in sorted(by):
        if panic and len(by[i]) > panic:
            continue
        n = 0
        for t in sorted(by[i], key=rank):
            if n >= PER_DAY:
                break
            if live.get(t['s'], -1) >= i:
                continue
            c = code(t) if callable(code) else code
            h = t['nxt'] - 1 if hold == 'res' else hold
            x = run(t, c, h, target, stop)
            if x:
                live[t['s']] = i + x[1]
                out.append((t['d'],) + x)
                n += 1
    return out


def line(tr):
    def one(a):
        if not a:
            return 'none'
        v = [x[1] for x in a]
        return 'n %4d win %4.1f avg %5.1f worst %4d days %.1f' % (len(v), 100 * sum(x > 0 for x in v) / len(v), mean(v), min(v), mean([x[2] for x in a]))
    return one([x for x in tr if x[0] < '2025']) + ' | ' + one([x for x in tr if x[0] >= '2025'])


def insiders(syms):
    """{symbol: [(filed day, +/- ₹ crore)]} promoter / director market trades filed with NSE (public PIT list)"""
    import live_feed
    import insider
    nse, out, a = live_feed.Nse(), defaultdict(list), dt.date(2021, 12, 1)
    while a < dt.date(2026, 6, 1):
        b = (a + dt.timedelta(days=32)).replace(day=1)
        for sym, t, side, who, cr, _ in insider.fetch(nse, a, b - dt.timedelta(days=1)) or []:
            if sym in syms and side in 'BS':
                day = dt.date.fromisoformat(t[:10]) + dt.timedelta(days=1 if t[11:] > '15:00' else 0)
                out[sym].append((day.isoformat(), cr if side == 'B' else -cr))
        a = b
    return out


def main():
    al = panel()
    print('script-days', len(al), min(t['d'] for t in al), max(t['d'] for t in al))
    q = [t for t in al if t['quiet']]
    ins = insiders({t['s'] for t in al})
    print('insider filings', sum(map(len, ins.values())), 'scripts', len(ins), 'last', max((x[0] for v in ins.values() for x in v), default='-'))
    for t in q:
        lo = (dt.date.fromisoformat(t['d']) - dt.timedelta(days=10)).isoformat()
        got = [c for d, c in ins.get(t['s'], ()) if lo < d <= t['d']]
        t['ib'], t['is'] = sum(c for c in got if c > 0), -sum(c for c in got if c < 0)
    q26 = [t for t in q if t['d'] < '2026-04']
    print('\n== insiders of the last 10 days: price on the right side after 5 / 10 trading days, against any day')
    base = lambda a: lambda k: [t[k] for t in a if t[k] is not None]
    for name, sel, sg in (('any day', q26, 1), ('bought 1 Cr+', [t for t in q26 if t['ib'] >= 1 and t['ib'] > 2 * t['is']], 1),
                          ('bought 5 Cr+', [t for t in q26 if t['ib'] >= 5 and t['ib'] > 2 * t['is']], 1), ('bought 25 Cr+', [t for t in q26 if t['ib'] >= 25 and t['ib'] > 2 * t['is']], 1),
                          ('sold 5 Cr+', [t for t in q26 if t['is'] >= 5 and t['is'] > 2 * t['ib']], -1), ('sold 50 Cr+', [t for t in q26 if t['is'] >= 50 and t['is'] > 2 * t['ib']], -1)):
        o = []
        for a, b in (('0', '2025'), ('2025', '9')):
            r = [t for t in sel if a <= t['d'] < b]
            for k in ('f5', 'f10'):
                v = [sg * x for x in base(r)(k)]
                o.append('%s n %5d right %4.1f avg %5.2f%%' % (k, len(v), 100 * sum(x > 0 for x in v) / max(1, len(v)), mean(v) or 0))
        print('%-14s' % name, ' | '.join(o))
    ok = lambda t: (1 if t['ib'] >= 5 and t['ib'] > 2 * t['is'] else -1 if t['is'] >= 5 and t['is'] > 2 * t['ib'] else 0)
    for lab, up, dn in (('credit', 'BUPS', 'BECS'), ('debit', 'BUCS', 'BEPS'), ('synthetic', 'SYNL', 'SYNS')):
        for s_ in (1, -1):
            print('insider %+d %-10s hold 10' % (s_, lab), line(book([t for t in q26 if ok(t) == s_], up if s_ > 0 else dn, 10, 9, 9, lambda t: -max(t['ib'], t['is']))))

    trap = [t for t in q if t['div'] is not None and t['div'] >= 15 and t['rng'] < 1.2 * t['iv'] * 100 / math.sqrt(252) * 1.66]
    top = [t for t in q if t['ivp'] is not None and t['ivp'] >= 95]
    sell = list({(t['s'], t['d']): t for t in trap + top}.values())
    good = [t for t in sell if t['r'] >= S.EXP and not t['wake']]
    side = lambda up, dn: lambda t: up if t['dir'] > 0 else dn
    rich = lambda t: -t['r']
    mom = lambda t: -abs(t['mom20'])
    print('\n== expensive scripts, seller side: which structure (hold 5 and 10, target x stop)')
    exp = [t for t in q if t['r'] >= S.EXP and not t['wake']]
    for name, rows, code, panic in (('good, no trend FLY', [t for t in good if not t['dir']], 'FLY', P.PANIC), ('good, any FLY', good, 'FLY', P.PANIC), ('good, any condor', good, 'CON', P.PANIC),
                                    ('good, trend, spread', [t for t in good if t['dir']], side('BUPS', 'BECS'), P.PANIC), ('expensive, no trend, condor', [t for t in exp if not t['dir']], 'CON', None),
                                    ('expensive, trend, spread', [t for t in exp if t['dir']], side('BUPS', 'BECS'), None), ('1.5x, trend, spread', [t for t in exp if t['dir'] and t['r'] >= 1.5], side('BUPS', 'BECS'), None),
                                    ('expensive, up trend', [t for t in exp if t['dir'] > 0], 'BUPS', None), ('expensive, down trend', [t for t in exp if t['dir'] < 0], 'BECS', None)):
        for hold, tg, sl in ((5, 9, 9), (5, .25, .5), (10, 9, 9), (10, .5, 1.5), (10, .5, 9)):
            print('%-28s hold %2d t %.2f s %.1f' % (name, hold, tg, sl), line(book(rows, code, hold, tg, sl, rich, panic)))
    drop = [t for t in q if t['div'] is not None and t['div'] <= -15 and t['r'] <= S.CHEAP]
    print('\n== IV fell 15%+ and cheap')
    for hold in (1, 2, 3):
        for sl in (.25, 9):
            tr = book(drop, 'STR', hold, 9, sl, lambda t: t['r'])
            v = sorted((x[1] for x in tr), reverse=True)
            print('hold %d stop %.2f' % (hold, sl), line(tr), '| avg without the best 5 trades %.1f' % mean(v[5:]))


    # the rules exactly as strategy_calls.py uses them -> BACKTEST there (news, deals and OI are not in it: no history)
    sig = {(t['s'], t['d']) for t in sell}
    rows = defaultdict(list)
    for t in q:
        c = S.seller(t, (t['s'], t['d']) in sig)
        if c:
            rows[c].append(t)
        elif t['dir']:
            rows[('BUCS' if t['dir'] > 0 else 'BEPS') if t['r'] <= S.CHEAP else ('SYNL' if t['dir'] > 0 else 'SYNS')].append(t)
    rows['STR'], rows['PRE'] = drop, [t for t in al if t['nxt'] in (5, 6)]
    out = {}
    print('\n== final rules')
    for c, (trial, hold, tg, sl) in S.RULES.items():
        rk = (lambda t: t['r']) if c in ('STR', 'PRE') else mom if trial and c != 'BUPS' else rich
        tr = book(rows[c], c, 'res' if c == 'PRE' else hold, tg, sl, rk, P.PANIC if c == 'FLY' else None)
        print('%-5s' % c, line(tr))
        out[c] = [dict(n=len(a), win=round(100 * sum(x[1] > 0 for x in a) / len(a), 1), avg=round(mean([x[1] for x in a]), 1), worst=round(min(x[1] for x in a)))
                  for a in ([x for x in tr if x[0] < '2025'], [x for x in tr if x[0] >= '2025']) if a]
    print('BACKTEST =', out)


if __name__ == '__main__':
    main()
