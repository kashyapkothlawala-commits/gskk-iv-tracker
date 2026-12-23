"""Strategy calls (private): picks a strategy for a script from all the site's data and tracks it on paper.

No order is ever placed. Every call has a fixed maximum loss (a hedge, or an option that was bought).
  expensive options (IV assumes 1.3x+ the real movement, stock calm, no result / ban / bad news near):
    FLY   hedged short straddle     IV jumped 15 %+ without a move, or IV in the top 5 % of its year
    CON   iron condor               no trend
    BECS  bear call spread          down trend
    BUPS  bull put spread           up trend                                            (trial)
  long options:
    STR   long straddle             IV fell 15 %+ in a day and the options are cheap
    PRE   long straddle             result in 5-6 trading days, out the day before it   (trial)
  a direction from trend + news / insiders / bulk deals, options not expensive (trial):
    BUCS / BEPS  call / put debit spread, when options are cheap
    SYNL / SYNS  synthetic long / short future with a hedge option, at a normal IV
TRIAL strategies had no profit after costs in backtest_strategy.py (or could not be tested, like news):
they are kept apart on the page and only the live record can show whether they work.

The calls live in the private Supabase bucket 'owner' (supabase/setup.sql parts 8 and 9: the admin and the
members the admin allows), never in docs/data. The repo and its Actions logs are public: print counts only.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY. Runs in collect-iv.yml after paper_calls.py.
"""
import bisect
import datetime as dt
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paper_calls as P  # noqa: E402
from oi_snapshot import CHAIN_DIR, DATA, read, safe  # noqa: E402

FILE = 'strategy_calls.json'
RANGE = 1.596 / math.sqrt(252)      # IV -> high-low range per day (same as build_ivmove.py)
EXP, CHEAP = 1.3, 0.9               # IV's estimate / real movement
OFF = 9                             # "no target" / "no stop": the hedge is the limit
# strategy: trial?, hold (trading days), target, stop (x premium; x max loss for BUCS BEPS SYNL SYNS)
RULES = {'FLY': (0, 5, 0.25, 0.5), 'CON': (0, 10, 0.5, 1.5), 'BECS': (0, 10, OFF, OFF), 'STR': (0, 3, OFF, OFF),
         'BUPS': (1, 10, OFF, OFF), 'PRE': (1, 6, OFF, OFF),
         'BUCS': (1, 10, 0.5, 0.5), 'BEPS': (1, 10, 0.5, 0.5), 'SYNL': (1, 10, 0.5, 0.5), 'SYNS': (1, 10, 0.5, 0.5)}
PREMIUM = ('FLY', 'CON', 'STR', 'PRE', 'BUPS', 'BECS')
PER_DAY, DAY, OPEN = 2, (5, 2), (12, 6)       # new a day per strategy; new a day and open: (tested, trial)
BAL = 1 / 3                                   # ATM call / put volume: the smaller at least a third of the bigger

# printed by backtest_strategy.py (see the page): [2022-24, 2025-26], profit / loss in % of the maximum loss
BACKTEST = {
    'FLY': [dict(n=356, win=76.7, avg=8.3, worst=-70), dict(n=120, win=65.8, avg=5.5, worst=-68)],
    'CON': [dict(n=843, win=74.9, avg=8.0, worst=-96), dict(n=463, win=73.0, avg=6.6, worst=-102)],
    'BECS': [dict(n=308, win=77.6, avg=8.3, worst=-98), dict(n=236, win=75.0, avg=7.6, worst=-100)],
    'STR': [dict(n=144, win=47.9, avg=13.0, worst=-51), dict(n=118, win=62.7, avg=32.8, worst=-45)],
    'BUPS': [dict(n=477, win=68.1, avg=0.7, worst=-105), dict(n=169, win=63.9, avg=0.8, worst=-98)],
    'PRE': [dict(n=473, win=42.5, avg=-0.7, worst=-70), dict(n=358, win=44.1, avg=1.6, worst=-62)],
    'BUCS': [dict(n=334, win=43.4, avg=-2.9, worst=-75), dict(n=331, win=32.6, avg=-14.6, worst=-79)],
    'BEPS': [dict(n=178, win=43.3, avg=-1.4, worst=-85), dict(n=249, win=38.6, avg=-7.0, worst=-91)],
    'SYNL': [dict(n=965, win=41.5, avg=-8.5, worst=-84), dict(n=667, win=40.6, avg=-8.2, worst=-76)],
    'SYNS': [dict(n=645, win=43.7, avg=-3.6, worst=-85), dict(n=623, win=47.2, avg=-0.8, worst=-77)],
}


# ---------------------------------------------------------------- rules (shared with the backtest)

def waking(a5, a20, est, over):
    return bool(over >= 3 or (a5 and (a5 > est or a5 >= 1.25 * a20)))


def trend(close):
    if len(close) < 50:
        return 0
    c, m20, m50, mom = close[-1], sum(close[-20:]) / 20, sum(close[-50:]) / 50, 100 * (close[-1] / close[-21] - 1)
    return 1 if c > m20 > m50 and mom > 6 else -1 if c < m20 < m50 and mom < -6 else 0


def look(rows, tr, hot, j, cl, cur):
    """movement of the script up to candle j against the IV: dict, or None with too little data"""
    def calm(n, need):
        x = [tr[k] for k in range(max(0, j - n + 1), j + 1) if k not in hot and tr[k]]
        return sum(x) / len(x) if len(x) >= need else None
    a5, a20 = calm(5, 3), calm(20, 14)
    if not a20 or j < 50:
        return None
    est = cur * RANGE
    over = sum(1 for k in range(j - 4, j + 1) if rows[k - 1][0] in cl and tr[k] and tr[k] > cl[rows[k - 1][0]] * RANGE)
    close = [r[4] for r in rows[j - 49:j + 1]]
    return {'r': est / a20, 'est': est, 'a20': a20, 'a5': a5, 'wake': waking(a5, a20, est, over),
            'dir': trend(close), 'mom20': 100 * (close[-1] / close[-21] - 1)}


def seller(x, signal):
    """strategy for an expensive, calm script"""
    if x['r'] < EXP or x['wake']:
        return None
    return 'FLY' if signal else 'CON' if not x['dir'] else 'BECS' if x['dir'] < 0 else 'BUPS'


def shape(code, s, em):
    """legs (qty, 'C'/'P', wanted strike); em = expected move till expiry"""
    return {'FLY': [(-1, 'C', s), (1, 'C', s + 1.5 * em), (-1, 'P', s), (1, 'P', s - 1.5 * em)],
            'CON': [(-1, 'C', s + .5 * em), (1, 'C', s + 1.5 * em), (-1, 'P', s - .5 * em), (1, 'P', s - 1.5 * em)],
            'STR': [(1, 'C', s), (1, 'P', s)], 'PRE': [(1, 'C', s), (1, 'P', s)],
            'BUPS': [(-1, 'P', s - .3 * em), (1, 'P', s - 1.3 * em)], 'BECS': [(-1, 'C', s + .3 * em), (1, 'C', s + 1.3 * em)],
            'BUCS': [(1, 'C', s), (-1, 'C', s + em)], 'BEPS': [(1, 'P', s), (-1, 'P', s - em)],
            'SYNL': [(1, 'C', s), (-1, 'P', s), (1, 'P', s - em)], 'SYNS': [(1, 'P', s), (-1, 'C', s), (1, 'C', s + em)]}[code]


def payoff(legs, x):
    return sum(q * (max(0, x - k if cp == 'C' else k - x) - p) for q, cp, k, p in legs)


def levels(code, legs, target, stop):
    """max loss, target, stop per share"""
    mx = -min(payoff(legs, x) for x in [0] + [l[2] for l in legs] + [10 * legs[0][2]])
    unit = abs(sum(q * p for q, _, _, p in legs)) if code in PREMIUM else mx
    return mx, target * unit, min(stop * unit, 0.95 * mx)


def shown(legs):
    """(max profit or None when it is open-ended, break-even prices)"""
    ks = [0] + sorted({l[2] for l in legs}) + [10 * legs[0][2]]
    v = [payoff(legs, k) for k in ks]
    be = [a + (b - a) * va / (va - vb) for a, b, va, vb in zip(ks, ks[1:], v, v[1:]) if va * vb < 0]
    return (None if v[-1] > v[-2] + 1e-6 or v[0] > v[1] + 1e-6 else max(v)), be


# ---------------------------------------------------------------- news, insiders, bulk deals

POS = re.compile(r'\b(bag|bags|bagged|wins?|won|secures?|secured|receives?|received)\b.{0,40}\b(order|contract|project|loa)s?\b|letter of award|work order|'
                 r'\b(net )?profit\b.{0,25}\b(rises?|rose|up|jumps?|surges?|grows?|soars?|doubles?|higher)|beats? estimates|'
                 r'usfda (approval|nod)|zero observation|clean chit|\bupgrade[sd]?\b|raises? (target|guidance|stake)|promoters?.{0,20}(buy|bought|acquire|increase)', re.I)
NEG = re.compile(r'\bnet loss\b|profit\b.{0,25}\b(falls?|fell|drops?|declines?|down|slumps?|plunges?|lower)|misses? estimates|lowers? guidance|penalt(y|ies)|show.?cause|\braid|'
                 r'\bfraud|\bprobe\b|investigation|sebi (order|bans?)|tax demand|gst demand|warning letter|form 483|import alert|\bdefault|insolvency|downgrade[sd]?\b|'
                 r'(resign|cessation).{0,60}\b(ceo|cfo|md|managing director|auditor)|invocation of pledge|promoters?.{0,20}(sell|sold|offload)|stake sale|\bfire\b|explosion|shut.?down', re.I)
PIT = re.compile(r'(regulation|reg\.?) ?7 ?\(2\)|insider trading\) regulations.{0,40}disclosure|disclosure.{0,80}insider trading', re.I)
WINDOW = re.compile(r'trading window', re.I)


def news_view(items, since, critical=lambda x: None):
    """{symbol: {'n': +/-/0, 'bad': headline that blocks option selling, 'h': headline, 'pit': filing}} from Live News items"""
    out = {}
    for x in items:
        if (x.get('t') or '') < since or x.get('c') == 'blk':
            continue
        t = (x.get('h') or '') + ' ' + (x.get('sub') or '')
        pit = bool(PIT.search(t) and not WINDOW.search(t))
        if x.get('z') and not pit:
            continue
        up, dn = bool(POS.search(t)), bool(NEG.search(t))
        big = bool(critical(x)) or x.get('lvl') == 3
        for s in (x.get('ss') or [x.get('s')]):
            if not s:
                continue
            o = out.setdefault(s, {'n': 0, 'bad': '', 'h': '', 'pit': ''})
            o['n'] += (up and not dn) - (dn and not up)
            if up != dn and not o['h']:
                o['h'] = (x.get('h') or '')[:140]
            if (big or (dn and not up)) and not o['bad']:
                o['bad'] = (x.get('h') or '')[:140]
            if pit and not o['pit']:
                o['pit'] = (x.get('h') or '')[:140]
    return out


def deal_view(items):
    """{symbol: net ₹ crore} of the bulk / block deals; a client that bought and sold the same stock is only trading"""
    by = {}
    for x in items:
        m = x.get('c') == 'blk' and re.match(r'(?:Bulk|Block) deal: (.*?) (bought|sold) ', x.get('h') or '')
        if m and x.get('cr'):
            c = by.setdefault((x['s'], m.group(1).lower()), [0, 0])
            c[m.group(2) == 'sold'] += x['cr']
    out = {}
    for (s, _), (b, v) in by.items():
        if min(b, v) <= 0.2 * max(b, v):
            out[s] = out.get(s, 0) + b - v
    return out


def insider_view(rows):
    """{symbol: net ₹ crore} market buying minus selling by promoters / directors (insider.py)"""
    out = {}
    for s, _, side, _, cr, _ in rows or []:
        if side in 'BS':
            out[s] = out.get(s, 0) + (cr if side == 'B' else -cr)
    return out


def sign(v, least):
    return 0 if v is None or abs(v) < least else 1 if v > 0 else -1


# ---------------------------------------------------------------- picking

def scripts(now):
    """everything the rules look at, one dict per script; the reasons a script is left out are counted"""
    from build_analytics import load_iv, load_px, load_results, true_range
    from build_signals import clean_daily
    from build_traps import trading_days, with_today
    today = now.date()
    iv, px = load_iv(), load_px()
    tdays, res = trading_days({'NIFTY': px.get('NIFTY') or []}, iv, today), load_results(today)
    im = {r['s']: r for r in (read(os.path.join(DATA, 'ivmove.json')) or {}).get('rows', [])}
    sig = read(os.path.join(DATA, 'signals.json')) or {'rows': []}
    codes = {r['s']: {k for k, _ in r['sig']} for r in sig['rows'] if not (r['ban'] or r['doubt'])}
    oi = {r['s']: r for r in (read(os.path.join(DATA, 'oi.json')) or {}).get('rows', [])}
    out = []
    for s, m in im.items():
        if s not in iv or s not in px or m['d'] != today.isoformat() or m['why']:
            continue        # ban, no liquid strike, doubtful or old IV
        raw = iv[s]['raw']
        cl, _, _ = clean_daily(raw)
        rows, _ = with_today(px[s], raw.get('px') or [])
        days, hot, last = [r[0] for r in rows], set(), None
        for d, _ in res.get(s, []):
            k = bisect.bisect_left(days, d.isoformat())
            hot.update((k, k + 1))
            last = d if d < today else last
        tr = [true_range(r[2], r[3], r[4], rows[i - 1][4] if i else None) for i, r in enumerate(rows)]
        x = look(rows, tr, hot, len(rows) - 1, cl, m['iv'])
        if x:
            x.update(s=s, sec=m['sec'], iv=m['iv'], sig=codes.get(s, set()), bu=(oi.get(s) or {}).get('bu'),
                     nxt=m['resd'] if m['resd'] is not None else 99, sure=not m['resx'],
                     after=last is None or (today - last).days >= 3, st=raw.get('st') or [])
            out.append(x)
    return out, sig, tdays


def choose(x, news, deal, ins):
    """(strategy, checks) for one script, or (None, reason)"""
    n = news.get(x['s']) or {}
    ns, ds, us = sign(n.get('n', 0), 1), sign(deal.get(x['s']), 25), sign(ins.get(x['s']), 5)
    ck = {'r': round(x['r'], 2), 'est': round(x['est'], 2), 'a20': round(x['a20'], 2), 'a5': round(x['a5'], 2) if x['a5'] else None,
          'dir': x['dir'], 'mom': round(x['mom20'], 1), 'news': ns, 'nh': n.get('h') or '', 'deal': round(deal.get(x['s'], 0), 1),
          'ins': round(ins.get(x['s'], 0), 1), 'pit': n.get('pit') or '', 'bu': x['bu'], 'res': x['nxt'] if x['nxt'] < 99 else None}
    if x['nxt'] in (5, 6) and x['sure']:
        return 'PRE', ck
    if x['nxt'] <= 10 or not x['after']:
        return None, 'result'
    code = seller(x, x['sig'] & {'TRAP_SELL', 'IV_TOP5_SELL'})
    if code:
        # a seller needs quiet: no bad or critical news, and nobody big on the other side of a spread
        if n.get('bad'):
            return None, 'news'
        if x['dir'] and code != 'FLY' and -x['dir'] in (ns, ds, us):
            return None, 'against'
        return code, ck
    if 'IV_DROP_BUY' in x['sig'] and x['r'] <= CHEAP:
        return 'STR', ck
    d = x['dir']
    if d and x['r'] < EXP and d in (ns, ds, us) and -d not in (ns, ds, us) and x['bu'] not in (('SB', 'LU') if d > 0 else ('LB', 'SC')):
        return ('BUCS' if d > 0 else 'BEPS') if x['r'] <= CHEAP else ('SYNL' if d > 0 else 'SYNS'), ck
    return None, 'none'


def rank(code, x, ck):
    """best first, the same order as the backtest"""
    if code in ('STR', 'PRE'):
        return x['r']
    if code in ('BUCS', 'BEPS', 'SYNL', 'SYNS'):
        return -10 * sum(bool(ck[k]) for k in ('news', 'deal', 'ins')) - abs(x['mom20']) / 100
    return -x['r']


def build(code, chain, iv):
    """legs [qty, 'C'/'P', strike, price] from strikes that really trade, or None"""
    s, t = chain['spot'], P.years(chain['t'], chain['exp'])
    em = s * iv * math.sqrt(t)
    if em <= 0:
        return None
    ok = {cp: {r['k']: p for r in chain['rows'] for p, real in [P.quote(chain, cp, r['k'], iv, t)] if real} for cp in 'CP'}
    both = sorted(set(ok['C']) & set(ok['P']), key=lambda k: abs(k - s))
    if not both or abs(both[0] - s) > 0.35 * em:
        return None
    atm, legs = both[0], []
    for q, cp, want in shape(code, s, em):
        k = atm if want == s else min(ok[cp], key=lambda k: abs(k - want))
        if want != s and abs(k - want) > 0.35 * em:
            return None
        legs.append([q, cp, k, ok[cp][k]])
    if len({(cp, k) for _, cp, k, _ in legs}) < len(legs):
        return None
    paid = sum(q * p for q, _, _, p in legs)
    if code in ('FLY', 'CON', 'BUPS', 'BECS', 'BUCS', 'BEPS'):      # premium that cannot be true for the width
        w = max(abs(a[2] - b[2]) for a in legs for b in legs if a[1] == b[1])
        if not 0.1 * w <= (paid if code in ('BUCS', 'BEPS') else -paid) <= 0.85 * w:
            return None
    return legs


def balance(chain):
    """smaller / bigger traded volume of the ATM call and put"""
    r = min(chain['rows'], key=lambda r: abs(r['k'] - chain['spot']))
    a, b = ((r[k] or {}).get('v') or 0 for k in 'cp')
    return min(a, b) / max(a, b) if a and b else 0


def exit_day(code, day, exp, tdays, nxt):
    after = [d for d in tdays if day < d < exp]
    n = nxt - 1 if code == 'PRE' else RULES[code][1]
    return after[:n][-1] if after[:n] else None


def open_new(book, xs, sig, tdays, chains, lots, news, deal, ins, now):
    today = now.date().isoformat()
    if sig.get('asof') != today:
        return 'nodata', 0
    if sig.get('expiry_week'):
        return 'expiry', 0
    if sum(bool(x['sig'] & {'TRAP_SELL', 'IV_TOP5_SELL'}) for x in xs) > P.PANIC:
        return 'panic', 0
    if now.strftime('%H:%M') < P.ENTRY_FROM:
        return 'early', 0
    skip = {c['s'] for c in book['calls'] if c['st'] == 'O' or today in (c['t'][:10], (c.get('xt') or '')[:10])}
    new = {}
    for c in book['calls']:
        if c['t'][:10] == today:
            new[c['k']] = new.get(c['k'], 0) + 1
    left = [min(DAY[t] - sum(v for k, v in new.items() if RULES[k][0] == t),
                OPEN[t] - sum(c['st'] == 'O' and RULES[c['k']][0] == t for c in book['calls'])) for t in (0, 1)]
    got = []
    for x in xs:
        code, ck = choose(x, news, deal, ins)
        if code:
            got.append((list(RULES).index(code), rank(code, x, ck), code, x, ck))
    order = {}
    for g in sorted(got, key=lambda g: g[:2]):       # one of each strategy in turn, best first
        order.setdefault(g[0], []).append(g)
    queue = sorted(((i, k, g) for k, a in order.items() for i, g in enumerate(a)), key=lambda q: q[:2])
    n = 0
    for _, _, (_, _, code, x, ck) in queue:
        trial, _, target, stop = RULES[code]
        if x['s'] in skip or left[trial] <= 0 or new.get(code, 0) >= PER_DAY:
            continue
        ch = chains(x['s'])
        if not ch or not ch.get('spot') or ch['t'][:10] != today or ch['t'][11:] < P.ENTRY_FROM:
            continue
        ck['bal'] = round(balance(ch), 2)
        if ck['bal'] < BAL and code in ('FLY', 'CON', 'STR', 'PRE'):
            continue
        day = [v for t, v in x['st'] if t[:10] == today]
        ck['st'] = round(100 * (day[-1] / day[0] - 1), 1) if len(day) > 1 and day[0] else None
        by = exit_day(code, now.date(), dt.date.fromisoformat(ch['exp']), tdays, x['nxt'])
        legs = build(code, ch, x['iv'] / 100) if by else None
        if not legs:
            continue
        mx, tg, sl = levels(code, legs, target, stop)
        top, be = shown(legs)
        if mx <= 0 or (top is not None and top <= 0):
            continue
        rd = lambda v: None if v is None else round(v, 2)
        book['calls'].append({'id': '%s-%s' % (x['s'], today), 's': x['s'], 'k': code, 't': ch['t'], 'spot': ch['spot'], 'iv': x['iv'],
                              'exp': ch['exp'], 'by': by.isoformat(), 'lot': (lots.get(x['s']) or {}).get('lot'), 'legs': legs,
                              'c0': rd(P.cost([l[3] for l in legs], ch['spot'])), 'mx': rd(mx), 'mp': rd(top), 'be': [rd(b) for b in be],
                              'tg': None if target == OFF else rd(tg), 'sl': None if stop == OFF else rd(sl), 'ck': ck, 'st': 'O', 'm': []})
        skip.add(x['s'])
        new[code] = new.get(code, 0) + 1
        left[trial] -= 1
        n += 1
    return ('ok' if n else 'limit' if got and max(left) <= 0 else 'held' if got else 'none'), n


# ---------------------------------------------------------------- tracking

def mark(c, chain, iv):
    """profit / loss per share if the call is closed now, after costs, and whether a price was estimated"""
    same = chain['exp'] == c['exp']
    t, val, prices, est = P.years(chain['t'], c['exp']), 0.0, [], False
    for q, cp, k, p0 in c['legs']:
        p, real = P.quote(chain, cp, k, iv, t) if same else (P.model(cp, chain['spot'], k, t, iv), False)
        val += q * (p - p0)
        prices.append(p)
        est = est or not real
    val = max(-c['mx'], val if c['mp'] is None else min(c['mp'], val))
    return val - c['c0'] - P.cost(prices, chain['spot']), est


def track(book, chains, ivs):
    n = 0
    for c in book['calls']:
        if c['st'] != 'O':
            continue
        ch, last = chains(c['s']), c['m'][-1] if c['m'] else [c['t'], c['spot'], 0, 0]
        if not ch or not ch.get('spot') or ch['t'] <= last[0]:
            continue
        ts, spot = ch['t'], ch['spot']
        if not 0.7 < spot / last[1] < 1.3:     # split / bonus: the strikes were changed, check by hand
            P.close(c, ts, last[2], 'X')
            continue
        pnl, est = mark(c, ch, ivs(c['s']) or c['iv'] / 100)
        c['m'].append([ts, spot, round(pnl, 2), 1 if est else 0])
        n += 1
        if c['sl'] is not None and pnl <= -c['sl']:
            P.close(c, ts, pnl, 'S')
        elif c['tg'] is not None and pnl >= c['tg']:
            P.close(c, ts, pnl, 'T')
        elif ts[:10] > c['by'] or (ts[:10] == c['by'] and ts[11:] >= P.ENTRY_FROM):
            P.close(c, ts, pnl, 'E')
    return n


def outside(now):
    """Live News items (3 days) and NSE's insider list (10 days). A source that fails is simply not used."""
    items, rows, ok = [], [], {'news': 0, 'ins': 0}
    try:
        import live_feed
        import store
        b = store.client()
        d = json.loads(b.download('live_news.json')) if b else read(os.path.join(DATA, 'live_news.json')) or {}
        items = d.get('items') or []
        ok['news'] = 1 if (d.get('t') or '')[:10] == now.date().isoformat() else 0
        import insider
        rows = insider.fetch(live_feed.Nse(), now.date() - dt.timedelta(days=10), now.date()) or []
        ok['ins'] = 1 if rows else 0
        crit = live_feed.critical_kind
    except Exception as e:  # noqa: BLE001
        print('strategy calls: a news source failed', type(e).__name__)
        crit = lambda x: None
    since = (now - dt.timedelta(hours=48)).strftime('%Y-%m-%d %H:%M')
    return news_view(items, since, crit), deal_view(items), insider_view(rows), ok


def update(book, now):
    cache = {}

    def chains(s):
        if s not in cache:
            cache[s] = read(os.path.join(CHAIN_DIR, safe(s) + '.json'))
        return cache[s]

    def ivs(s):
        d = (read(os.path.join(DATA, 'sym', safe(s) + '.json')) or {}).get('iv') or []
        return d[-1][1] / 100 if d and d[-1][1] else None

    marked = track(book, chains, ivs)
    xs, sig, tdays = scripts(now)
    news, deal, ins, ok = outside(now) if now.strftime('%H:%M') >= P.ENTRY_FROM and not sig.get('expiry_week') else ({}, {}, {}, book.get('src') or {})
    lots = (read(os.path.join(DATA, 'contracts.json')) or {}).get('c') or {}
    note, new = open_new(book, xs, sig, tdays, chains, lots, news, deal, ins, now)
    book.update(updated=now.strftime('%Y-%m-%d %H:%M'), note=note, src=ok, bt=BACKTEST, rules={k: list(v) for k, v in RULES.items()})
    return marked, new


def main():
    b = P.storage()
    if not b:
        print('strategy calls: no Supabase secrets, skipped')
        return
    book = {'calls': []}
    if any(f['name'] == FILE for f in b.list()):       # exists but unreadable = stop, never start a new record
        book = json.loads(b.download(FILE))
    marked, new = update(book, dt.datetime.now(P.IST))
    b.upload(FILE, json.dumps(book, separators=(',', ':')).encode(),
             {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('strategy calls: %d updated, %d new, %d in the record (%s)' % (marked, new, len(book['calls']), book['note']))


if __name__ == '__main__':
    main()
