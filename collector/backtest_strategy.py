"""Backtest behind the strategy calls (strategy_calls.py). Prints totals only: the Actions log is public.

  python collector/store.py pull && python collector/backtest_strategy.py

Needs docs/data: sym/ and old/vol.json (IV since Jan 2022) and px/ (daily OHLC).
There are no historical option prices, so premiums are Black-Scholes ESTIMATES from the ATM IV (paper_calls.model).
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
    iv, px = load_iv(), load_px()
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
            calm = lambda n, need: (lambda x: mean(x) if len(x) >= need else None)([tr[k] for k in range(j - n + 1, j + 1) if k not in hot and tr[k]])
            a5, a20, a60 = calm(5, 3), calm(20, 14), calm(60, 40)
            if not a20:
                continue
            est = cur * S.RANGE
            over = sum(1 for k in range(j - 4, j + 1) if rows[k - 1][0] in cl and tr[k] and tr[k] > cl[rows[k - 1][0]] * S.RANGE)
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
                        'r': est / a20, 'r60': est / a60 if a60 else None, 'wake': S.waking(a5, a20, est, over), 'nxt': nxt, 'quiet': quiet,
                        'dir': S.trend(close[:j + 1]), 'mom5': 100 * (c / close[j - 5] - 1), 'mom20': 100 * (c / close[j - 20] - 1),
                        'ma50': mean(close[j - 49:j + 1]), 'hi20': max(r[2] for r in rows[j - 20:j]), 'lo20': min(r[3] for r in rows[j - 20:j]),
                        'f5': 100 * (close[j + 5] / c - 1) if j + 5 < len(rows) else None,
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


def main():
    al = panel()
    print('script-days', len(al), min(t['d'] for t in al), max(t['d'] for t in al))
    q = [t for t in al if t['quiet']]

    print('\n== direction only: how often the price is on the right side 5 trading days later (2022-24 | 2025-26)')
    rules = {'any day, up': lambda t: 1,
             'trend (scanner rule)': lambda t: t['dir'],
             'trend up only': lambda t: max(0, t['dir']), 'trend down only': lambda t: min(0, t['dir']),
             'close above/below 20-day range': lambda t: 1 if t['S'] > t['hi20'] else -1 if t['S'] < t['lo20'] else 0,
             'dip in an up trend / bounce in a down trend': lambda t: 1 if t['S'] > t['ma50'] and t['mom5'] < -3 else -1 if t['S'] < t['ma50'] and t['mom5'] > 3 else 0,
             'against a 20-day move of 12%+': lambda t: -1 if t['mom20'] > 12 else 1 if t['mom20'] < -12 else 0}
    for name, f in rules.items():
        o = []
        for a, b in (('0', '2025'), ('2025', '9')):
            x = [f(t) * t['f5'] for t in q if a <= t['d'] < b and t['f5'] is not None and f(t)]
            o.append('n %6d right %4.1f avg %5.2f%%' % (len(x), 100 * sum(v > 0 for v in x) / max(1, len(x)), mean(x) or 0))
        print('%-46s' % name, ' | '.join(o))

    trap = [t for t in q if t['div'] is not None and t['div'] >= 15 and t['rng'] < 1.2 * t['iv'] * 100 / math.sqrt(252) * 1.66]
    top = [t for t in q if t['ivp'] is not None and t['ivp'] >= 95]
    sell = {(t['s'], t['d']): t for t in trap + top}.values()
    good = [t for t in sell if t['r'] >= S.EXP and not t['wake']]
    rich = lambda t: -t['r']
    print('\n== hedged short straddle (FLY)')
    for name, rows in (('trap', trap), ('IVP 95+', top), ('either', sell), ('either + expensive', [t for t in sell if t['r'] >= S.EXP]),
                       ('either + calm', [t for t in sell if not t['wake']]), ('either + expensive + calm', good)):
        for hold in (3, 5):
            print('%-28s hold %d' % (name, hold), line(book(rows, 'FLY', hold, 9, 9, rich, P.PANIC)))
    for tg in (0.25, 0.4, 9):
        for sl in (0.3, 0.5, 9):
            print('good hold 5 target %.2f stop %.2f x premium' % (tg, sl), line(book(good, 'FLY', 5, tg, sl, rich, P.PANIC)))

    print('\n== long straddle (STR)')
    pre = [t for t in al if t['nxt'] in (5, 6)]
    drop = [t for t in q if t['div'] is not None and t['div'] <= -15]
    cheap = lambda a: [t for t in a if t['r'] <= S.CHEAP]
    for name, rows, hold in (('result in 5-6 days', pre, 'res'), ('  and cheap', cheap(pre), 'res'), ('IV fell 15%+', drop, 1), ('  and cheap', cheap(drop), 1), ('IV fell 15%+, 3 days', drop, 3)):
        for sl in (0.25, 9):
            print('%-28s stop %.2f' % (name, sl), line(book(rows, 'STR', hold, 9, sl, lambda t: t['r'])))

    print('\n== with a direction: every structure on every IV level (trend rule)')
    side = lambda up, dn: lambda t: up if t['dir'] > 0 else dn
    tr = [t for t in q if t['dir']]
    lv = {'expensive': [t for t in tr if t['r'] >= S.EXP and not t['wake']], 'normal': [t for t in tr if S.CHEAP < t['r'] < S.EXP], 'cheap': [t for t in tr if t['r'] <= S.CHEAP]}
    for name, rows in lv.items():
        for lab, c in (('credit spread', side('BUPS', 'BECS')), ('debit spread', side('BUCS', 'BEPS')), ('synthetic + hedge', side('SYNL', 'SYNS'))):
            for hold in (5, 10):
                for tg, sl in ((9, 9), (0.5, 0.5)):
                    print('%-10s %-18s hold %2d target/stop %.1f' % (name, lab, hold, tg), line(book(rows, c, hold, tg, sl, lambda t: -abs(t['mom20']))))
    for up in (1, -1):
        x = [t for t in tr if t['dir'] == up]
        print('trend %+d, synthetic, hold 10' % up, line(book(x, side('SYNL', 'SYNS'), 10, 9, 9, lambda t: -abs(t['mom20']))))


if __name__ == '__main__':
    main()
