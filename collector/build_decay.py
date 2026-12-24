"""Next Month Decay page (docs/decay.html): which stocks suit selling NEXT-month options, hedged, around the monthly expiry.

The idea (KASHYAP): sell the next month 6-8 days before this month's expiry and close about a week after it.
tools/backtest_decay.py tested it on NSE's real option closes, 2012-2026. Sold in every stock it earned nothing after costs,
because the price moves give the decay back. It did earn in stocks that pass these rules, in 2012-21 and in 2022-26:
  dear     next-month ATM IV higher than on 70 % of the last 250 days, and its daily range estimate (IV x 1.596 / sqrt(252))
           1.2x or more of the average range of the last 60 days (result days left out)
  result   none before that month's expiry. One in its last 5 trading days is allowed and marked: it did clearly worse
  update   no quarterly business update (sales, loans, production) expected before the day to close: data/quarter_updates.csv.
           Such stocks, ready and sold before a quarter's end (hedged, 2022-26): 40 trades, 48 % won, -3.3 %; in other months
           +9.1 %. Not so in 2012-21 (24 trades, +6.2 %). The STATS below still have these trades in them
  calm     no trend, not at the edge of the 20-day range, last 5 days not wilder than usual. Without it the profit was smaller
  time     sold 8 to 4 trading days before expiry; 3 to 1 days before was weaker; from expiry day on it lost
  exit     5 trading days after expiry
  traded   5+ contracts in the next month's ATM call and put
F&O ban, bad news and big bulk / block deals are checked live and could not be tested. Nobody can see secret news in data:
a sudden jump of the next-month IV is only shown as a warning.

Source of the numbers: NSE's daily files, the same as in the test. history_raw/ (build_history.py) and the option file of the
last day. So it runs after build_history.py, every evening and morning. Result: next_decay.json in the private bucket
'owner' (admin, and the members with the "Next Month Decay" tick, supabase/setup.sql part 11).
  python collector/build_decay.py [folder with the yearly csv.gz files]     writes docs/data/next_decay.json instead
The repo and its Actions logs are public: print counts only.
"""
import bisect
import csv
import datetime as dt
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import business_updates as U  # noqa: E402
import history_days as H  # noqa: E402
import paper_calls as P  # noqa: E402
import strategy_calls as S  # noqa: E402
from build_analytics import DATA, dump, load_results  # noqa: E402
from build_history import ex_dates, read_raw  # noqa: E402
from build_trapcheck import clean  # noqa: E402

FILE = 'next_decay.json'
RANK, DEAR, YEAR = 0.7, 1.2, 250       # the two "dear" limits
EDGE, WAKE = 0.05, 1.25                # calm: place in the 20-day range; movement of 5 days / 20 days
FIRST, BEST, LAST, EXIT = -8, -4, -1, 5   # trading days from this month's expiry
WEEK = 5                               # a result in the last days of the sold month
MINVOL = 5                             # contracts of the ATM call and put
SHORT, WING = 0.5, 1.5                 # condor strikes, in expected moves till expiry
SAFE = 2                               # an update can come this many days before the earliest day seen so far
JUMP = 1.15                            # next-month IV / middle of the 5 days before
DEAL = 25                              # crore

# tools/backtest_decay.py: [2012-21, 2022-26], first day a stock fits, closed 5 trading days after expiry, after costs.
# con = hedged (iron condor), % of the maximum loss; str = ATM call + put without a hedge, % of the premium
# each: [trades, won %, average %, 1 trade in 20 lost more than this %]. The limits were chosen after a look at both halves
STATS = {
    'all': {'con': [[2513, 57, -2.4, -44], [5336, 59, -1.5, -44]], 'str': [[3864, 63, -2.5, -75], [6073, 65, 0.2, -66]]},       # every stock
    'A': {'con': [[128, 73, 6.4, -25], [379, 71, 5.6, -35]], 'str': [[215, 73, 10.6, -39], [482, 76, 11.4, -46]]},             # ready
    'B': {'con': [[253, 62, 0.5, -45], [530, 67, 2.7, -35]], 'str': [[432, 67, 2.7, -65], [707, 72, 7.7, -48]]},               # price not calm
    'A_week': {'con': [[17, 76, 5.4, -25], [55, 62, 0.2, -51]], 'str': [[33, 73, 6.5, -63], [72, 74, 7.2, -47]]},              # result in the last week
    'late': {'con': [[341, 69, 2.2, -29], [459, 70, 4.2, -27]], 'str': [[446, 72, 5.7, -40], [500, 77, 9.3, -41]]},            # ready, 3-1 days before
    'after': {'con': [[295, 58, -1.9, -31], [484, 57, -2.4, -39]], 'str': [[306, 62, -2.0, -50], [488, 62, -2.6, -57]]},       # ready, 1-3 days after
}


# ---------------------------------------------------------------- shared with the test

def features(rows, ex, res):
    """{day: what the rules look at} of one stock. rows = [day, o, h, l, c, iv1, iv2] oldest first, raw prices;
    ex = ex-dates; res = result days (ISO)"""
    x = clean([[r[0], r[1] or r[4], r[2] or r[4], r[3] or r[4], r[4]] for r in rows], ex)
    d = [r[0] for r in x]
    h, l, c = (np.array([r[k] for r in x], dtype=float) for k in (2, 3, 4))
    pc = np.r_[c[:1], c[:-1]]
    tr = 100 * (np.maximum(h, pc) - np.minimum(l, pc)) / c
    for r in res:
        k = bisect.bisect_left(d, r)
        tr[k:k + 2] = np.nan                       # a result day and the day after it are not usual movement
    iv2 = np.array([r[6] or np.nan for r in rows], dtype=float)

    def calm(i, n, need):
        v = tr[max(0, i - n + 1):i + 1]
        v = v[~np.isnan(v)]
        return float(v.mean()) if len(v) >= need else None
    out = {}
    for i in range(60, len(d)):
        hi, lo = h[i - 19:i + 1].max(), l[i - 19:i + 1].min()
        back = rows[i][4] / c[i]                   # today's shares -> shares of that day
        f = {'c': rows[i][4], 'adj': c[i], 'hi': hi * back, 'lo': lo * back, 'pos': (c[i] - lo) / (hi - lo) if hi > lo else 0.5,
             'a5': calm(i, 5, 3), 'a20': calm(i, 20, 14), 'a60': calm(i, 60, 40), 'dir': S.trend(list(c[i - 49:i + 1])),
             'iv1': rows[i][5], 'iv2': rows[i][6]}
        w = iv2[max(0, i - YEAR):i + 1]
        w, b = w[~np.isnan(w)], iv2[i - 5:i]
        b = b[~np.isnan(b)]
        if rows[i][6]:
            f['rank'] = float((w <= iv2[i]).mean()) if len(w) > 100 else None
            f['jump'] = float(iv2[i] / np.median(b)) if len(b) >= 3 else None
            f['r'] = iv2[i] * S.RANGE / f['a60'] if f['a60'] else None
        out[d[i]] = f
    return out


def dear(f):
    return bool(f.get('rank') is not None and f.get('r') and f['rank'] >= RANK and f['r'] >= DEAR)


def restless(f):
    """why the price is not calm: [] when it is"""
    return (['trend'] if f['dir'] else []) + (['edge'] if not EDGE <= f['pos'] <= 1 - EDGE else []) + \
        (['wake'] if f['a5'] and f['a20'] and f['a5'] >= WAKE * f['a20'] else [])


def result_kind(res, day, end, late, out):
    """'' = no result between day and the expiry end, 'week' = only in its last days (from late on, after the exit day out),
    'no' = earlier; all ISO dates"""
    nxt = next((r for r in res if r > day), None)
    return '' if not nxt or nxt > end else 'week' if nxt >= late and nxt > out else 'no'


def condor(opt, s, iv, t):
    """[(qty, 'C'/'P', strike, close)] of the hedged sale, or None. opt = {(cp, strike): (close, contracts)}, iv as a fraction"""
    em, legs = s * iv * math.sqrt(t), []

    def pick(cp, sign, want, past):
        """traded strike nearest to want; a close far from its model price is an old trade"""
        ok = []
        for (a, k), (p, v) in opt.items():
            if a == cp and v > 0 and p > 0 and sign * (k - past) > 0:
                fair = P.model(cp, s, k, t, iv)
                if abs(p - fair) <= max(0.5 * fair, 0.004 * s):
                    ok.append((k, p))
        return min(ok, key=lambda x: abs(x[0] - want)) if ok else None
    for cp, sign in (('C', 1), ('P', -1)):
        a = pick(cp, sign, s + sign * SHORT * em, s)
        b = a and pick(cp, sign, s + sign * WING * em, a[0])
        if not b or b[1] >= a[1] or abs(b[0] - a[0]) < 0.4 * (WING - SHORT) * em:
            return None
        legs += [(-1, cp, *a), (1, cp, *b)]
    cr, w = credit(legs)
    return legs if 0.1 * w <= cr <= 0.85 * w else None


def credit(legs):
    """(premium received, widest side) per share"""
    return -sum(q * p for q, _, _, p in legs), max(abs(legs[0][2] - legs[1][2]), abs(legs[2][2] - legs[3][2]))


# ---------------------------------------------------------------- live

def next_results(results, today):
    """{script: ([ISO dates], first coming one is only expected)}: known dates, else last year's date + 1 year"""
    out = {}
    for s, v in results.items():
        ds = [d for d, _ in v]
        guess = 0
        if not any(d > today for d in ds):
            last = ds[-1] if ds else None
            nxt = next((e for d in ds for e in [dt.date(d.year + 1, d.month, min(d.day, 28))] if e >= today and (e - last).days > 45), None)
            if nxt:
                ds, guess = ds + [nxt], 1
        out[s] = ([d.isoformat() for d in ds], guess)
    return out


def updates():
    """{script: (day of the month, what)}: companies that publish numbers right after each quarter, before the full result.
    From the NSE filings (business_updates.py); the lines of quarter_updates.csv fill in the others, like ANGELONE and CANBK"""
    with open(os.path.join(os.path.dirname(DATA), '..', 'data', 'quarter_updates.csv')) as f:
        out = {r['script']: (int(r['day']), r['what']) for r in csv.DictReader(f)}
    return {**out, **U.quarterly(dt.date.today())}


def next_update(day, asof):
    """the first January, April, July or October date with this day of the month after asof (ISO)"""
    d = dt.date.fromisoformat(asof)
    m = [dt.date(y, q, day).isoformat() for y in (d.year, d.year + 1) for q in (1, 4, 7, 10)]
    return next(x for x in m if x > asof)


def chains(day, exp):
    """{script: {(cp, strike): (close, contracts)}}, {script: lot} of one expiry, from NSE's option file of the day"""
    blob = H.fetch('fo', day)
    if not blob:
        raise SystemExit('next month decay: NSE has no option file for %s' % day)
    h, rd = H.table(blob)
    ty, sy, ex, st, op, cl, vo, lo = (h[x] for x in ('FinInstrmTp', 'TckrSymb', 'XpryDt', 'StrkPric', 'OptnTp', 'ClsPric', 'TtlTradgVol', 'NewBrdLotQty'))
    out, lots = {}, {}
    for r in rd:
        if r[ty] == 'STO' and r[ex][:10] == exp:
            s = r[sy].strip()
            lots[s] = int(H.num(r[lo]))
            if H.num(r[vo]) > 0:
                out.setdefault(s, {})[r[op][0], H.num(r[st])] = (H.num(r[cl]), H.num(r[vo]))
    return out, lots


def phase(o):
    return 'wait' if o < FIRST else 'best' if o <= BEST else 'late' if o <= LAST else 'hold' if o < EXIT else 'exit'


def calendar(days, off, until):
    """trading days: the known ones and the coming weekdays without holidays, up to until"""
    out, d = list(days), dt.date.fromisoformat(days[-1])
    while d.isoformat() < until:
        d += dt.timedelta(1)
        if d.weekday() < 5 and d not in off and (d.month, d.day) not in S.FIXED:
            out.append(d.isoformat())
    return out


def build(raw, now, off, outside, ban, events, chain_of=chains):
    known = sorted({r['d'] for r in raw})
    asof = known[-1]
    last = [r for r in raw if r['d'] == asof]
    common = lambda k: max({r[k] for r in last if r[k]}, key=[r[k] for r in last].count)
    e1, e2 = common('e1'), common('e2')
    tdays = calendar(known, off, (dt.date.fromisoformat(e2) + dt.timedelta(45)).isoformat())
    pos = {d: i for i, d in enumerate(tdays)}
    at = lambda e: bisect.bisect_right(tdays, e) - 1               # a holiday on expiry day moves it to the day before
    trade = tdays[pos[asof] + 1]                                   # the day the page is used for
    before = [at(e) for e in {r['e1'] for r in raw if r['e1']} if e <= asof]
    a = max(before, default=-99)                                   # the last expiry, while its week is still running
    after = pos[trade] - a <= EXIT
    if not after:
        a = at(e1)
    end, key = (e1, '1') if after and e1 > asof else (e2, '2')     # the month that is sold
    o, ph = pos[trade] - a, phase(pos[trade] - a)
    out_day, late = tdays[a + EXIT], tdays[at(end) - WEEK + 1]
    by = {}
    for r in raw:
        by.setdefault(r['s'], []).append(r)
    results = next_results(load_results(now.date()), now.date())
    opt, lots = chain_of(dt.date.fromisoformat(asof), end)
    news, deal, ok = outside
    window = [tdays[i] for i in range(a + FIRST, a + LAST + 1) if tdays[i] <= asof]
    exd, rows, upd = ex_dates(), [], updates()
    for s, rs in sorted(by.items()):
        if rs[-1]['d'] != asof:
            continue
        res, guess = results.get(s, ([], 0))
        # after expiry the sold month has become the first one; the test looked at the next month's IV on every day
        ft = features([[r['d'], r['o'], r['h'], r['l'], r['c'], r['iv1'], r['iv2']] for r in rs], exd.get(s, ()), res)
        f, line = ft.get(asof), rs[-1]
        if not f:
            continue
        kind = result_kind(res, asof, end, late, out_day)
        nxt = next((r for r in res if r > asof), None)
        if guess and nxt and not kind and nxt <= (dt.date.fromisoformat(end) + dt.timedelta(7)).isoformat():
            kind = 'week'                          # only expected so far: it can still move into the last days of the month
        iv, k, jodi = line['iv' + key], line['k' + key], None
        q = opt.get(s, {})
        if k:
            jodi = line['ce' + key] + line['pe' + key]
        traded = min(q.get(('C', k), (0, 0))[1], q.get(('P', k), (0, 0))[1]) if k else 0
        first = next((w for w in window if w in ft and dear(ft[w]) and not restless(ft[w]) and
                      result_kind(res, w, end, late, out_day) != 'no'), None)
        up = next_update(upd[s][0], asof) if s in upd else None      # the open trade must be closed before it
        soon = bool(up) and (dt.date.fromisoformat(up) - dt.timedelta(SAFE)).isoformat() <= out_day
        n = news.get(s) or {}
        no = (['few'] if not iv or traded < MINVOL else []) + (['res'] if kind == 'no' else []) + \
            (['just'] if any(tdays[pos[asof] - 1] <= r <= asof for r in res) else []) + (['ban'] if s in ban else []) + \
            (['news'] if n.get('bad') else []) + (['cheap'] if not dear(f) else []) + (['upd'] if soon else [])
        move = restless(f)
        row = {'s': s, 'c': f['c'], 'g': 'X' if no else 'B' if move else 'A', 'no': no, 'mv': move, 'iv': iv, 'rk': f.get('rank'), 'r': f.get('r'),
               'a60': f['a60'], 'hi': f['hi'], 'lo': f['lo'], 'pos': f['pos'], 'dir': f['dir'], 'res': nxt, 'guess': guess, 'rw': int(kind == 'week'),
               'jump': f['jump'] if (f.get('jump') or 0) >= JUMP else None, 'bad': n.get('bad') or '', 'deal': deal.get(s) if abs(deal.get(s, 0)) >= DEAL else None,
               'up': up if up and up <= end else None,
               'by': max(trade, max(d for d in tdays if d < up[:8] + '01')) if soon else None,   # who sold it earlier: out by the quarter's end
               'k': k, 'j': jodi, 'lot': lots.get(s), 'f': first}
        if first:
            z, y = ft[first], next(r for r in rs if r['d'] == first)
            row['fc'] = z['adj'] * f['c'] / f['adj']                # the price of that day in today's shares
            row['fj'] = 100 * (y['ce2'] + y['pe2']) / y['c'] if y['k2'] else None
        t = (dt.date.fromisoformat(end) - dt.date.fromisoformat(asof)).days / 365
        legs = condor(q, f['c'], iv / 100, t) if not no and t > 0 else None
        if legs:
            cr, w = credit(legs)
            row['legs'], row['cr'], row['mx'] = [list(x) for x in legs], cr, w - cr
        rows.append({a: round(v, 4) if isinstance(v, float) else v for a, v in row.items()})
    return {'t': now.strftime('%Y-%m-%d %H:%M'), 'asof': asof, 'day': trade, 'ph': ph, 'o': o, 'exp': tdays[a], 'end': end, 'from': tdays[a + FIRST],
            'best': tdays[a + BEST], 'last': tdays[a + LAST], 'out': out_day, 'late': late, 'rows': rows, 'src': ok,
            'ev': [e for e in events if asof < e['date'] <= end], 'stats': STATS}


def events():
    with open(os.path.join(os.path.dirname(DATA), '..', 'data', 'events.csv')) as f:
        return [{'date': r['date'], 'event': r['event']} for r in csv.DictReader(f) if int(r['impact'] or 0) >= 2]


def main():
    now = dt.datetime.now(P.IST)
    years = [now.year - 1, now.year] if now.month > 6 else [now.year - 2, now.year - 1, now.year]
    local = sys.argv[1] if len(sys.argv) > 1 else None
    b = None if local else P.storage()
    if not local and not b:
        print('next month decay: no Supabase secrets, skipped')
        return
    raw = []
    for y in years:
        if local:
            path = os.path.join(local, '%d.csv.gz' % y)
            blob = open(path, 'rb').read() if os.path.exists(path) else None
        else:
            have = {f['name'] for f in b.list('history_raw', {'limit': 1000})}
            blob = b.download('history_raw/%d.csv.gz' % y) if '%d.csv.gz' % y in have else None
        raw += read_raw(blob) if blob else []
    if not raw:
        raise SystemExit('next month decay: no history yet, run "F&O history since 2008" first')
    if local:
        d = build(raw, now, set(), ({}, {}, {'news': 0}), set(), events())
        dump(FILE, d)
    else:
        import live_feed
        news, deal, _, ok = S.outside(now)
        n = live_feed.read_json(os.path.join(DATA, 'news.json')) or {}
        d = build(raw, now, S.holidays(now), (news, deal, ok), set((n.get('ban') or {}).get('syms') or []), events())
        if any(f['name'] == FILE for f in b.list('', {'limit': 1000})):
            old = json.loads(b.download(FILE))
            if old.get('lv') and old['asof'] == d['asof'] and old['end'] == d['end']:
                d['lv'] = old['lv']                # today's strike prices (decay_live.py) stay when the list is made again
        b.upload(FILE, json.dumps(d, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('next month decay: %s, %s, ready %d, price check %d of %d' % (
        d['asof'], d['ph'], sum(r['g'] == 'A' for r in d['rows']), sum(r['g'] == 'B' for r in d['rows']), len(d['rows'])))


if __name__ == '__main__':
    main()
