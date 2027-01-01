"""Backtest behind the paper calls (paper_calls.py): iron condor sold when IV is in the top 5 % of its year.

  python collector/backtest_paper.py            -> result of the chosen rule + a table of other levels

Needs docs/data (python collector/store.py pull): sym/ and old/vol.json (IV since Jan 2022), px/ (daily OHLC).
There are no historical option prices, so premiums are Black-Scholes ESTIMATES from the ATM IV.
 - signal and entry at the close, same filters as build_signals.py (no result near, not expiry week, no bad reading)
 - each day: open, then the worse of High / Low, then close; IV = 9:30 reading at the open, 15:25 at the close
 - a stop hit inside the day is filled half way between the stop and the day's worst price; a gap through the
   stop is filled at the open; the target is only checked at the open and the close
 - costs as in paper_calls.py; profit / loss in % of the most the trade can lose
 - portfolio as live: at most 5 new calls a day, 10 open, none on a day with more than 40 signals
Levels were chosen on 2022-24. The panic-day filter was added after seeing April 2025 and April 2026, so the
2025-26 result is not a clean out-of-sample test. Past results, not a guarantee.
"""
import bisect
import datetime as dt
import json
import math
import os
from collections import defaultdict

import paper_calls as P
from build_analytics import DATA, load_iv, load_json, load_px, load_results, next_expiry
from build_traps import trading_days

GAPS = ((100, 1), (250, 2.5), (500, 5), (1000, 10), (2500, 20), (5000, 50))


def strikes(s, t, iv, short, wing):
    g = next((g for lim, g in GAPS if s < lim), 100)
    em = s * iv * math.sqrt(t)
    c, p, w = round((s + short * em) / g) * g, round((s - short * em) / g) * g, max(g, round(wing * em / g) * g)
    return ([(-1, 'C', c), (1, 'C', c + w), (-1, 'P', p), (1, 'P', p - w)], w) if c >= p else None


def value(legs, s, t, iv):
    pr = [P.model(cp, s, k, t, iv) for _, cp, k in legs]
    return -sum(q * p for (q, _, _), p in zip(legs, pr)), P.cost(pr, s)


def signals():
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
        days, rows = sorted(cl), px[s]
        at, rd = {r[0]: i for i, r in enumerate(rows)}, [d for d, _ in res.get(s, [])]
        for i in range(150, len(days)):
            d, cur = days[i], cl[days[i]]
            day, j = dt.date.fromisoformat(d), at.get(d)
            hist = [cl[x] for x in days[max(0, i - 250):i]]
            if j is None or j < 20 or day not in pos or cur / cl[days[i - 1]] >= 1.5 or \
                    100 * sum(h < cur for h in hist) / len(hist) < 95:
                continue
            exp = next_expiry(day, tdays)
            k = bisect.bisect_left(rd, day)
            if pos.get(exp, 0) - pos[day] < 5 or (k < len(rd) and (rd[k] - day).days <= 10) or (k and (day - rd[k - 1]).days < 3):
                continue
            seg = [r for r in rows[j + 1:j + 1 + P.HOLD] if dt.date.fromisoformat(r[0]) < exp]
            chain = [rows[j]] + seg
            if not seg or any(abs(b[1] / a[4] - 1) > 0.3 for a, b in zip(chain, chain[1:])):   # split / bonus
                continue
            rv = math.sqrt(0.361 * sum(math.log(r[2] / r[3]) ** 2 for r in rows[j - 19:j + 1]) / 20 * 252) * 100
            out.append({'s': s, 'd': d, 'i': pos[day], 'iv': cur / 100, 'S': rows[j][4], 'rank': cur / rv if rv else 0,
                        'T': (exp - day).days / 365,
                        'seg': [(r, (exp - dt.date.fromisoformat(r[0])).days / 365, cl.get(r[0]), am.get(r[0])) for r in seg]})
    return out


def path(t, short, wing):
    """credit, width, entry cost and the profit / loss (open, worst, close, exit cost) of every day"""
    got = strikes(t['S'], t['T'], t['iv'], short, wing)
    if not got:
        return None
    legs, w = got
    cr, c0 = value(legs, t['S'], t['T'], t['iv'])
    if not 0.1 * w <= cr <= 0.8 * w:
        return None
    days, prev = [], t['iv']
    for r, ty, c, o in t['seg']:
        c, o = c / 100 if c else prev, o / 100 if o else prev
        pl = lambda s, v: cr - value(legs, s, ty, v)[0]
        days.append((pl(r[1], o), min(pl(r[2], (o + c) / 2), pl(r[3], (o + c) / 2)), pl(r[4], c), value(legs, r[4], ty, c)[1]))
        prev = c
    return cr, w, c0, days


def trade(p, target, stop):
    cr, w, c0, days = p
    sl, tg = min(stop * cr, 0.95 * (w - cr)), target * cr
    for n, (o, lo, c, c1) in enumerate(days, 1):
        net = c0 + c1
        if o - net <= -sl:
            return o - net, n, 'S'
        if o - net >= tg:
            return o - net, n, 'T'
        if lo - net <= -sl:
            return (-sl + lo - net) / 2, n, 'S'
        if c - net >= tg:
            return c - net, n, 'T'
    return c - net, n, 'E'


def portfolio(sig, target, stop, short=P.SHORT_EM, wing=P.WING_EM, panic=P.PANIC):
    by, live, out = defaultdict(list), {}, []
    for t in sig:
        by[t['i']].append(t)
    for i in sorted(by):
        live = {s: e for s, e in live.items() if e > i}
        if len(by[i]) > panic:
            continue
        new = 0
        for t in sorted(by[i], key=lambda t: -t['rank']):
            if new >= P.MAX_DAY or len(live) >= P.MAX_OPEN:
                break
            p = t['s'] not in live and path(t, short, wing)
            if not p:
                continue
            r, n, why = trade(p, target, stop)
            live[t['s']] = i + n
            new += 1
            out.append((t['d'], 100 * r / (p[1] - p[0]), why, n))
    return out


def summary(tr):
    a = [x[1] for x in tr]
    if not a:
        return None
    win, loss = [v for v in a if v > 0], [v for v in a if v <= 0]
    return {'n': len(a), 'win': round(100 * len(win) / len(a), 1), 'avg': round(sum(a) / len(a), 1),
            'avgw': round(sum(win) / max(1, len(win)), 1), 'avgl': round(sum(loss) / max(1, len(loss)), 1),
            'worst': round(min(a)), 'days': round(sum(x[3] for x in tr) / len(a), 1),
            'tgt': round(100 * sum(x[2] == 'T' for x in tr) / len(a)), 'stop': round(100 * sum(x[2] == 'S' for x in tr) / len(a))}


def main():
    sig = signals()
    span = lambda tr: {'old': summary([x for x in tr if x[0] < '2025']), 'new': summary([x for x in tr if x[0] >= '2025'])}
    best = portfolio(sig, P.TARGET, P.STOP)
    print('signals', len(sig), 'from', min(t['d'] for t in sig), 'to', max(t['d'] for t in sig))
    print('BACKTEST =', json.dumps(dict(span(best), all=summary(best), frm=best[0][0], to=best[-1][0])))
    print('without the panic filter:', span(portfolio(sig, P.TARGET, P.STOP, panic=999)))
    for short, wing in ((0, 1.5), (0.5, 1.0), (0.8, 1.0)):
        for target in (0.35, 0.5, 0.65):
            for stop in (1.0, 1.5, 99):
                x = span(portfolio(sig, target, stop, short, wing))
                print('short %.1f wing %.1f target %.2f stop %4.1f' % (short, wing, target, stop),
                      *('| n %(n)d win %(win).1f avg %(avg).1f worst %(worst)d' % x[k] if x[k] else '| none' for k in ('old', 'new')))


if __name__ == '__main__':
    main()
