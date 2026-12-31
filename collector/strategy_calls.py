"""Strategy calls (private): picks a strategy for a script from all the site's data and tracks it on paper.

No order is ever placed. Every call has a fixed maximum loss (a hedge, or an option that was bought).
  expensive options (IV assumes 1.3x+ the real movement, stock calm, no result / ban / bad news near):
    FLY   hedged short straddle     IV jumped 15 %+ without a move, or IV in the top 5 % of its year
    CON   iron condor               no trend
    BECS  bear call spread          down trend
    BUPS  bull put spread           up trend                                            (trial)
  long options:
    EXPW  long straddle             the evening before expiry, premium far below the usual movement, till 3:25 on expiry day
    EXP2  the same, 2 trading days before expiry, 1 day                                       (trial)
    STR   long straddle             IV fell 15 %+ in a day and the options are cheap        (trial)
    PRE   long straddle             result in 5-6 trading days, out the day before it   (trial)
    CYC   long straddle             tomorrow is a date on which this stock often moved, 1 day (trial)
    GAN   long straddle             W.D. Gann day count + a confirmation candle, 2 days       (trial)
    UPD   long straddle             before a quarterly sales update (TRENT, TITAN ...), bought at the evening before the first day
                                    on which it can come, till the close of the day that knows it (business_updates.py) (trial)
    LOW   long straddle             no signal, the cheapest ones, 2 days: no longer made            (trial)
  a direction from trend + news / insiders / bulk deals, options not expensive (trial):
    BUCS / BEPS  call / put debit spread, when options are cheap
    SYNL / SYNS  synthetic long / short future with a hedge option, at a normal IV
TRIAL strategies had no steady profit after costs on real past option prices (tools/backtest_real_prices.py),
or could not be tested, like news:
they are kept apart on the page and only the live record can show whether they work.

The owner's rule: a call is made only if one would put one's own money in it. So a strategy that lost on past prices
makes no new call (worth()), the list is never filled up, and a day without a good setup has no call.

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
import business_updates as U  # noqa: E402
import paper_calls as P  # noqa: E402
from oi_snapshot import CHAIN_DIR, DATA, read, safe  # noqa: E402

FILE = 'strategy_calls.json'
RANGE = 1.596 / math.sqrt(252)      # IV -> high-low range per day (same as build_ivmove.py)
EXP, CHEAP = 1.3, 0.9               # IV's estimate / real movement
OFF = 9                             # "no target" / "no stop": the hedge is the limit
# strategy: trial?, hold (trading days), target, stop (x premium; x max loss for BUCS BEPS SYNL SYNS)
RULES = {'FLY': (0, 5, 0.25, 0.5), 'CON': (0, 10, 0.5, 1.5), 'BECS': (0, 10, OFF, OFF), 'EXPW': (0, 1, OFF, OFF),
         'EXP2': (1, 1, OFF, OFF), 'STR': (1, 3, OFF, OFF), 'CYC': (1, 1, OFF, OFF), 'GAN': (1, 2, OFF, OFF), 'UPD': (1, 6, OFF, OFF), 'LOW': (1, 2, OFF, OFF), 'BUPS': (1, 10, OFF, OFF), 'PRE': (1, 6, OFF, OFF),
         'BUCS': (1, 10, 0.5, 0.5), 'BEPS': (1, 10, 0.5, 0.5), 'SYNL': (1, 10, 0.5, 0.5), 'SYNS': (1, 10, 0.5, 0.5)}
PREMIUM = ('FLY', 'CON', 'STR', 'PRE', 'EXPW', 'EXP2', 'CYC', 'GAN', 'UPD', 'LOW', 'BUPS', 'BECS')
# not sold over a quarterly business update of the stock (data/quarter_updates.csv). FLY, CON and BECS, real prices, 2011-26:
# held over one 103 calls, average +0.5 %; the others +4.9 %. Few cases, so not certain
SELL = ('FLY', 'CON', 'BECS', 'BUPS')
SHORT = {'EXPW': 0.75, 'EXP2': 0.75, 'CYC': 0.9, 'GAN': 0.9, 'LOW': 1.0}  # 1-2 day straddles: premium / (what the stock usually moves till expiry), at most
LATE = (*SHORT, 'UPD')                         # closed in the last run of their last day
CYCLE = 2                                       # z-score from which a date counts as a cycle date (cycles.py)
PER_DAY, DAY, OPEN = 2, (5, 7), (12, 7)       # new a day per strategy (1-2 day trials: up to DAY); new a day and open: (tested, trial)
UPDATES = 8                                   # new UPD calls a day: they come only four times a year, so they have their own limit
MIN = 5                                       # LOW straddles a day in the backtest (live calls are not filled up any more)
ENTRY_TILL = '15:40'                          # new calls once a day: the 2:30 run (on the site at about 2:45), the 3:25 run only if that failed
UPDATE_TILL = 12                              # business updates of a quarter are out by this day of the month
LAST_RUN = '15:00'                            # the 1-2 day straddles are closed in the 3:25 run
BAL = 1 / 3                                   # ATM call / put volume: the smaller at least a third of the bigger

# printed by tools/backtest_real_prices.py with NSE's daily option prices: [2022-24, 2025-26, 2011-21], % of the maximum loss.
# The rules were chosen on 2022 and later; 2011-21 is a check on years they had never seen
BACKTEST = {
    'FLY': [dict(n=254, win=74.8, avg=6.1, worst=-96), dict(n=76, win=69.7, avg=5.1, worst=-62), dict(n=429, win=69.7, avg=5.6, worst=-104)],
    'CON': [dict(n=788, win=74.7, avg=5.4, worst=-105), dict(n=422, win=70.9, avg=3.6, worst=-108), dict(n=1702, win=69.1, avg=2.9, worst=-110)],
    'BECS': [dict(n=335, win=78.5, avg=8.8, worst=-106), dict(n=221, win=77.8, avg=6.9, worst=-106), dict(n=728, win=70.7, avg=1.8, worst=-116)],
    'EXPW': [dict(n=729, win=48.0, avg=33.9, worst=-104), dict(n=698, win=46.4, avg=19.6, worst=-104), dict(n=516, win=43.8, avg=17.2, worst=-103)],
    'EXP2': [dict(n=581, win=40.1, avg=8.4, worst=-72), dict(n=346, win=41.0, avg=10.4, worst=-70), dict(n=420, win=41.9, avg=5.5, worst=-57)],
    'STR': [dict(n=144, win=33.3, avg=-3.5, worst=-83), dict(n=92, win=35.9, avg=11.6, worst=-49), dict(n=304, win=38.2, avg=11.3, worst=-74)],
    'CYC': [dict(n=1403, win=26.7, avg=-2.0, worst=-102), dict(n=1167, win=30.0, avg=0.5, worst=-102), dict(n=2512, win=28.5, avg=-1.6, worst=-103)],
    'GAN': [dict(n=500, win=29.4, avg=-0.6, worst=-100), dict(n=543, win=36.8, avg=6.6, worst=-104), dict(n=948, win=35.7, avg=2.1, worst=-100)],
    'UPD': [dict(n=48, win=45.8, avg=3.0, worst=-19), dict(n=73, win=45.2, avg=11.6, worst=-23), dict(n=34, win=44.1, avg=12.1, worst=-22)],     # tools/backtest_updates.py, the last one from 2018
    'LOW': [dict(n=3382, win=30.5, avg=-0.7, worst=-102), dict(n=2263, win=28.9, avg=-0.2, worst=-102), dict(n=11542, win=31.0, avg=-1.3, worst=-102)],
    'BUPS': [dict(n=467, win=65.7, avg=-2.5, worst=-106), dict(n=161, win=62.7, avg=-2.5, worst=-104), dict(n=937, win=71.7, avg=3.3, worst=-108)],
    'PRE': [dict(n=470, win=36.8, avg=-0.6, worst=-76), dict(n=342, win=45.3, avg=2.4, worst=-74), dict(n=1488, win=38.3, avg=-0.7, worst=-80)],
    'BUCS': [dict(n=383, win=48.8, avg=4.3, worst=-104), dict(n=306, win=37.3, avg=-10.4, worst=-103), dict(n=904, win=38.2, avg=-10.5, worst=-114)],
    'BEPS': [dict(n=239, win=46.9, avg=4.3, worst=-105), dict(n=234, win=40.6, avg=-5.9, worst=-90), dict(n=643, win=46.2, avg=2.4, worst=-106)],
    'SYNL': [dict(n=954, win=43.3, avg=-5.7, worst=-104), dict(n=627, win=43.2, avg=-6.5, worst=-104), dict(n=2794, win=43.8, avg=-4.4, worst=-107)],
    'SYNS': [dict(n=700, win=48.1, avg=-1.3, worst=-103), dict(n=607, win=51.2, avg=2.6, worst=-91), dict(n=2187, win=46.2, avg=-1.1, worst=-107)],
}



def worth(code):
    """new calls only from a strategy that made money after costs on past prices: since 2022 and over all the years"""
    def total(rows):
        return sum(b['n'] * b['avg'] for b in rows)
    return total(BACKTEST[code][:2]) > 0 and total(BACKTEST[code]) > 0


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
            **{c: [(1, 'C', s), (1, 'P', s)] for c in ('STR', 'PRE', *LATE)},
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
                     after=last is None or (today - last).days >= 3, st=raw.get('st') or [], rows=rows)
            out.append(x)
    return out, sig, tdays


def checks(x, news, deal, ins):
    """what the page shows under "why this call"; news, deals and insiders as +1 / 0 / -1"""
    n = news.get(x['s']) or {}
    return {'r': round(x['r'], 2), 'est': round(x['est'], 2), 'a20': round(x['a20'], 2), 'a5': round(x['a5'], 2) if x['a5'] else None,
            'dir': x['dir'], 'mom': round(x['mom20'], 1), 'news': sign(n.get('n', 0), 1), 'nh': n.get('h') or '', 'deal': round(deal.get(x['s'], 0), 1),
            'ins': round(ins.get(x['s'], 0), 1), 'pit': n.get('pit') or '', 'bu': x['bu'], 'res': x['nxt'] if x['nxt'] < 99 else None}


def choose(x, news, deal, ins):
    """(strategy, checks) for one script, or (None, reason)"""
    ck = checks(x, news, deal, ins)
    ns, ds, us = ck['news'], sign(deal.get(x['s']), 25), sign(ins.get(x['s']), 5)
    if x['nxt'] in (5, 6) and x['sure']:
        return 'PRE', ck
    if x['nxt'] <= 10 or not x['after']:
        return None, 'result'
    code = seller(x, x['sig'] & {'TRAP_SELL', 'IV_TOP5_SELL'})
    if code:
        # a seller needs quiet: no bad or critical news, and nobody big on the other side of a spread
        if (news.get(x['s']) or {}).get('bad'):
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


def dates(xs, tdays, now):
    """adds x['cy'] (cycles.py): is the next trading day a cycle date or a Gann day of the stock?"""
    try:
        import cycles
    except ImportError:
        return
    for x in xs:
        if len(x['rows']) >= 300 and x['rows'][-1][0] == now.date().isoformat():
            x['cy'] = cycles.today(x['rows'], tdays)


def to_expiry(ch, tdays, today):
    """trading days left in the chain's series; 0 without a chain of today"""
    return sum(1 for d in tdays if today < d.isoformat() <= ch['exp']) if ch and ch.get('spot') and ch['t'][:10] == today else 0


def short(x, left):
    """1-2 day straddle strategies that fit the script today, best first (whether it is cheap is checked with the real premium)"""
    cy = x.get('cy')
    if not cy or not x['after'] or x['nxt'] <= 3 or left < 1:
        return []
    return [c for c, ok in (('EXPW', left == 1), ('EXP2', left == 2), ('CYC', cy['z'] >= CYCLE), ('GAN', cy['on'] and cy['conf']), ('LOW', True)) if ok]


def cheapness(x, chain, left):
    """ATM straddle premium / the usual movement of the stock till expiry (1 = fair)"""
    legs = build('EXPW', chain, x['iv'] / 100)
    if not legs or left < 1:
        return None
    return 100 * sum(l[3] for l in legs) / chain['spot'] / (0.5 * x['cy']['a20'] * math.sqrt(left))


def watch(xs, tdays, chains, today):
    """scripts for which the next trading day is a cycle date or a Gann day"""
    out = []
    for x in xs:
        cy = x.get('cy')
        if cy and (cy['z'] >= CYCLE or cy['gann']):
            ch = chains(x['s'])
            p = cheapness(x, ch, to_expiry(ch, tdays, today)) if to_expiry(ch, tdays, today) else None
            out.append([x['s'], cy['z'], cy['cyc'] if cy['z'] >= CYCLE else None, int(cy['gann']), round(p, 2) if p else None,
                        x['nxt'] if x['nxt'] < 99 else None])
    return sorted(out, key=lambda r: -r[1])


def rank(code, x, ck):
    """best first, the same order as the backtest"""
    if code in SHORT:
        return ck['rp']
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
    if not both or abs(both[0] - s) > (0.02 * s if code in LATE else 0.35 * em):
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
    after = [d for d in tdays if day < d and (d < exp or (d == exp and code in SHORT))]
    n = nxt - 1 if code == 'PRE' else RULES[code][1]
    return after[:n][-1] if after[:n] else None


def follow_updates(book, now):
    """an open UPD call ends on the day that knows the update, as soon as the filing is in the list"""
    known, off = None, set()
    for c in book['calls']:
        if c['k'] != 'UPD' or c['st'] != 'O':
            continue
        if known is None:
            known, off = U.load(), holidays(now)
        t = next((t for t in known.get((c['s'], U.BUY), []) if t.strftime('%Y-%m-%d %H:%M') > c['t']), None)
        if not t:
            continue
        d = t.date() + dt.timedelta(t.strftime('%H:%M') >= '15:30')
        while d.weekday() > 4 or d in off or (d.month, d.day) in FIXED:
            d += dt.timedelta(1)
        c['by'] = min(c['by'], d.isoformat())


def updates_due(today):
    """f(script, exit day) -> [expected day, what] of a quarterly business update (sales, loans) that can come before the exit,
    or None. The day is the earliest one seen, so an update can come from SAFE days before it until about the 12th."""
    try:
        from build_decay import SAFE, next_update, updates
        known = updates()
        since = today.replace(day=1) - dt.timedelta(1) if today.month in (1, 4, 7, 10) and today.day <= UPDATE_TILL else today
        due = {s: (next_update(day, since.isoformat()), what) for s, (day, what) in known.items()}
    except Exception as e:  # noqa: BLE001         a missing list must not stop the calls
        print('strategy calls: no business update list', type(e).__name__)
        return lambda s, by: None
    return lambda s, by: list(due[s]) if s in due and by >= (dt.date.fromisoformat(due[s][0]) - dt.timedelta(SAFE)).isoformat() else None


def open_new(book, xs, sig, tdays, chains, lots, news, deal, ins, now):
    today = now.date().isoformat()
    if sig.get('asof') != today:
        return 'nodata', 0
    if sum(bool(x['sig'] & {'TRAP_SELL', 'IV_TOP5_SELL'}) for x in xs) > P.PANIC:
        return 'panic', 0
    if not P.ENTRY_FROM <= now.strftime('%H:%M') <= ENTRY_TILL:       # later nobody can take the trade any more
        return 'early', 0
    book['entry'] = today
    held_over = updates_due(now.date())
    going = lambda c: c['st'] == 'O' and not (c['k'] in LATE and c['by'] <= today)      # not one that the 3:25 run closes today
    first = {c['s'] for c in book['calls'] if today in (c['t'][:10], (c.get('xt') or '')[:10]) or (c['st'] == 'O' and c['k'] == 'UPD')}
    skip = {c['s'] for c in book['calls'] if c['st'] == 'O' or today in (c['t'][:10], (c.get('xt') or '')[:10])}
    new = {}
    for c in book['calls']:
        if c['t'][:10] == today:
            new[c['k']] = new.get(c['k'], 0) + 1
    left = [min(DAY[t] - sum(v for k, v in new.items() if RULES[k][0] == t and k != 'UPD'),
                OPEN[t] - sum(going(c) and RULES[c['k']][0] == t and c['k'] != 'UPD' for c in book['calls'])) for t in (0, 1)]
    left.append(UPDATES - new.get('UPD', 0))
    due = U.to_buy(now.date(), tdays)
    got, week = [], sig.get('expiry_week')
    for x in xs:
        if worth('UPD') and x['s'] in due and x['s'] not in first:            # also when another call is open: this one is about one day
            ck = dict(checks(x, news, deal, ins), upd=due[x['s']])
            got.append((-1, rank('UPD', x, ck), 'UPD', x, ck))
            continue
        code, ck = (None, None) if week else choose(x, news, deal, ins)
        if code and worth(code):
            got.append((list(RULES).index(code), rank(code, x, ck), code, x, ck))
            continue
        ch = chains(x['s'])
        dte = to_expiry(ch, tdays, today)
        fit = [c for c in short(x, dte) if worth(c)]
        rp = cheapness(x, ch, dte) if fit else None
        code = next((c for c in fit if rp and rp <= SHORT[c]), None)
        if code:
            ck = dict(checks(x, news, deal, ins), rp=round(rp, 2), left=dte, z=x['cy']['z'], cyc=x['cy']['cyc'], gann=int(x['cy']['on']))
            got.append((list(RULES).index(code), rank(code, x, ck), code, x, ck))
    order = {}
    for g in sorted(got, key=lambda g: g[:2]):       # one of each strategy in turn, best first
        order.setdefault(g[0], []).append(g)
    queue = sorted(((i, k, g) for k, a in order.items() for i, g in enumerate(a)), key=lambda q: q[:2])
    n = 0
    for _, _, (_, _, code, x, ck) in queue:
        trial, _, target, stop = RULES[code]
        upd = code == 'UPD'
        box = 2 if upd else trial
        if x['s'] in (first if upd else skip) or left[box] <= 0 or (not upd and new.get(code, 0) >= (DAY[1] if trial and code in SHORT else PER_DAY)):
            continue
        ch = chains(x['s'])
        if not ch or not ch.get('spot') or ch['t'][:10] != today or ch['t'][11:] < P.ENTRY_FROM:
            continue
        ck['bal'] = round(balance(ch), 2)
        if ck['bal'] < BAL and code in ('FLY', 'CON', 'STR', 'PRE', *SHORT):
            continue
        day = [v for t, v in x['st'] if t[:10] == today]
        ck['st'] = round(100 * (day[-1] / day[0] - 1), 1) if len(day) > 1 and day[0] else None
        by = dt.date.fromisoformat(ck['upd']) if upd else exit_day(code, now.date(), dt.date.fromisoformat(ch['exp']), tdays, x['nxt'])
        if upd and ck['upd'] > ch['exp']:
            continue
        if by and code in SELL and held_over(x['s'], by.isoformat()):
            continue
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
        left[box] -= 1
        n += 1
    return ('ok' if n else 'limit' if got and max(left[:2]) <= 0 else 'held' if got else 'week' if week else 'none'), n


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
        elif ts[:10] > c['by'] or (ts[:10] == c['by'] and ts[11:] >= (LAST_RUN if c['k'] in LATE else P.ENTRY_FROM)):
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


FIXED = {(1, 26), (5, 1), (8, 15), (10, 2), (12, 25)}      # NSE is always shut; the rest comes from its holiday list


def holidays(now):
    """NSE trading holidays of this year and, when known, the next, for "the next trading day" """
    out = set()
    try:
        import live_feed
        for x in (live_feed.Nse().json('https://www.nseindia.com/api/holiday-master?type=trading') or {}).get('FO') or []:
            out.add(dt.datetime.strptime(x['tradingDate'], '%d-%b-%Y').date())
    except Exception as e:  # noqa: BLE001
        print('strategy calls: no holiday list', type(e).__name__)
    import nse_holidays
    return nse_holidays.fill(out, now.year, now.year + 1)


def update(book, now):
    cache = {}

    def chains(s):
        if s not in cache:
            cache[s] = read(os.path.join(CHAIN_DIR, safe(s) + '.json'))
        return cache[s]

    def ivs(s):
        d = (read(os.path.join(DATA, 'sym', safe(s) + '.json')) or {}).get('iv') or []
        return d[-1][1] / 100 if d and d[-1][1] else None

    follow_updates(book, now)
    marked = track(book, chains, ivs)
    xs, sig, tdays = scripts(now)
    news, deal, ins, ok = {}, {}, {}, book.get('src') or {}
    if now.strftime('%H:%M') >= P.ENTRY_FROM and sig.get('asof') == now.date().isoformat():
        news, deal, ins, ok = outside(now)
        off = holidays(now)
        tdays = [d for d in tdays if d <= now.date() or (d not in off and (d.month, d.day) not in FIXED)]
        dates(xs, tdays, now)
        book['watch'] = {'d': now.date().isoformat(), 'next': next(d for d in tdays if d > now.date()).isoformat(),
                         'rows': watch(xs, tdays, chains, now.date().isoformat())}
    lots = (read(os.path.join(DATA, 'contracts.json')) or {}).get('c') or {}
    if book.get('entry') == now.date().isoformat():       # the 2:30 run has made today's calls
        note, new = book['note'], 0
    else:
        note, new = open_new(book, xs, sig, tdays, chains, lots, news, deal, ins, now)
    held_over = updates_due(now.date())
    for c in book['calls']:
        c.pop('up', None)
        if c['st'] == 'O' and held_over(c['s'], c['by']):
            c['up'] = held_over(c['s'], c['by'])
    book.update(updated=now.strftime('%Y-%m-%d %H:%M'), note=note, src=ok, bt=BACKTEST, rules={k: list(v) for k, v in RULES.items()},
                off=[k for k in RULES if not worth(k)])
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
