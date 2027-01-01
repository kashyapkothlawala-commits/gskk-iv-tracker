"""Paper calls (admin only): turns the IV_TOP5_SELL signal into a hedged paper trade and tracks it.

No order is ever placed. Every call is an iron condor (4 legs) built from the site's option chain:
  sell a call and a put about half an expected move away, buy a call and a put further out as the hedge.
Rules (levels chosen on past data by backtest_paper.py):
  entry   14:30 or 15:25 run only (the backtest enters near the close), best IV / actual move first,
          at most 5 new calls a day and 10 open, none on a market-panic day (more than 40 signals)
  target  50 % of the premium received
  stop    loss of 1.5 x the premium received (never more than the hedge allows)
  time    10 trading days, or the day before expiry, whichever comes first
Later runs mark every open call with the option prices of that run, so a level touched between two runs
is seen late and the exit is booked at the price of the run that saw it. Losses are kept like wins.

The calls live in a separate private Supabase bucket ('owner', supabase/setup.sql part 8), not in the
'data' bucket that members can read, and never in docs/data (it is kept in the Actions cache).
The repo and its Actions logs are public: print counts only, never scripts, strikes or prices.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY. Runs in collect-iv.yml after build_signals.py.
"""
import datetime as dt
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oi_snapshot import CHAIN_DIR, DATA, read, safe  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BUCKET, FILE = 'owner', 'paper_calls.json'
RULE = 'IV_TOP5_SELL'
SHORT_EM, WING_EM = 0.5, 1.0        # short strikes / hedge distance, in expected moves till expiry
TARGET, STOP, HOLD = 0.5, 1.5, 10   # x premium, x premium, trading days
MAX_DAY, MAX_OPEN, PANIC = 5, 10, 40
ENTRY_FROM = '14:30'
MIN_DAYS = 5       # trading days to the option's expiry: near expiry the signal uses next-month IV, the chain does not
RATE = 0.065
COST_PREM, COST_SPOT = 0.015, 0.0001   # each way: 1.5 % of all premiums traded + 0.01 % of the share price

# printed by backtest_paper.py on 22-12-2026 (shown on the page): old = 2022-24, new = 2025-26, in % of max loss
BACKTEST = {'old': {'n': 223, 'win': 80.3, 'avg': 13.6, 'avgw': 26.6, 'avgl': -39.1, 'worst': -87, 'days': 6.8, 'tgt': 63, 'stop': 6},
            'new': {'n': 181, 'win': 74.0, 'avg': 7.9, 'avgw': 25.5, 'avgl': -42.4, 'worst': -94, 'days': 7.3, 'tgt': 52, 'stop': 8},
            'all': {'n': 404, 'win': 77.5, 'avg': 11.0, 'avgw': 26.1, 'avgl': -40.8, 'worst': -94, 'days': 7.0, 'tgt': 58, 'stop': 7},
            'frm': '2022-08-16', 'to': '2026-12-14'}


# ---------------------------------------------------------------- pricing (shared with the backtest)

def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def model(cp, s, k, t, iv):
    """Black-Scholes price; iv = ATM IV as a fraction, far strikes get a little more IV (skew)"""
    if t <= 0 or iv <= 0:
        return max(0.0, s - k if cp == 'C' else k - s)
    x = max(-4.0, min(4.0, math.log(k / s) / (iv * math.sqrt(max(t, 1 / 365)))))
    v = iv * (1 - 0.05 * x if x < 0 else 1 + 0.03 * x)
    q = v * math.sqrt(t)
    d = (math.log(s / k) + (RATE + v * v / 2) * t) / q
    c = s * ncdf(d) - k * math.exp(-RATE * t) * ncdf(d - q)
    return max(0.0, c if cp == 'C' else c - s + k * math.exp(-RATE * t))


def cost(prices, spot):
    """estimated brokerage, taxes and bid/ask loss for trading all legs once (per share)"""
    return COST_PREM * sum(prices) + COST_SPOT * spot


def levels(credit, width):
    """(target profit, stop loss, max loss) per share"""
    mx = width - credit
    return TARGET * credit, min(STOP * credit, 0.95 * mx), mx


# ---------------------------------------------------------------- live prices

def years(ts, exp):
    a = dt.datetime.strptime(ts, '%Y-%m-%d %H:%M')
    b = dt.datetime.combine(dt.date.fromisoformat(exp), dt.time(15, 30))
    return max(0.0, (b - a).total_seconds() / 86400 / 365)


def quote(chain, cp, k, iv, t):
    """(price, is it a real traded price) of one strike. An option that did not trade today, or whose
    last price is far from its model price (an old trade), is replaced by the model price."""
    fair = model(cp, chain['spot'], k, t, iv)
    for r in chain['rows']:
        if abs(r['k'] - k) < 0.01:
            q = r['c' if cp == 'C' else 'p']
            if q and q.get('l') and q.get('v') and abs(q['l'] - fair) <= max(0.5 * fair, 0.004 * chain['spot']):
                return q['l'], True
    return fair, False


def build(chain, iv):
    """the 4 legs [qty, 'C'/'P', strike, price] from strikes that really trade, or None"""
    s, t = chain['spot'], years(chain['t'], chain['exp'])
    em = s * iv * math.sqrt(t)
    if em <= 0:
        return None
    ok = {cp: [(k, p) for k in (r['k'] for r in chain['rows']) for p, real in [quote(chain, cp, k, iv, t)] if real]
          for cp in 'CP'}
    legs = []
    for cp, sign in (('C', 1), ('P', -1)):
        side = [(k, p) for k, p in ok[cp] if sign * (k - s) > 0]
        if len(side) < 2:
            return None
        sk, sp = min(side, key=lambda x: abs(x[0] - (s + sign * SHORT_EM * em)))
        far = [(k, p) for k, p in side if sign * (k - sk) > 0 and p < sp]
        if not far:
            return None
        wk, wp = min(far, key=lambda x: abs(x[0] - (sk + sign * WING_EM * em)))
        legs += [[-1, cp, sk, sp], [1, cp, wk, wp]]
    credit = -sum(q * p for q, _, _, p in legs)
    width = max(abs(legs[0][2] - legs[1][2]), abs(legs[2][2] - legs[3][2]))
    if not 0.1 * width <= credit <= 0.8 * width:   # too little premium for the risk, or prices that cannot be true
        return None
    return legs, credit, width


def mark(c, chain, iv):
    """profit / loss per share if the call is closed now, after costs, and whether a price was estimated"""
    same = chain['exp'] == c['exp']
    t, val, prices, est = years(chain['t'], c['exp']), 0.0, [], False
    for q, cp, k, _ in c['legs']:
        p, real = quote(chain, cp, k, iv, t) if same else (model(cp, chain['spot'], k, t, iv), False)
        val -= q * p
        prices.append(p)
        est = est or not real
    val = max(0.0, min(c['w'], val))   # closing can never cost less than 0 or more than the hedge width
    return c['cr'] - val - c['c0'] - cost(prices, chain['spot']), est


def exit_day(day, exp, tdays):
    after = [d for d in tdays if day < d < exp]
    return after[:HOLD][-1] if after else None


# ---------------------------------------------------------------- one run

def close(c, ts, pnl, why):
    c.update(st=why, xt=ts, pnl=round(pnl, 2))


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
            close(c, ts, last[2], 'X')
            continue
        pnl, est = mark(c, ch, ivs(c['s']) or c['iv'] / 100)
        c['m'].append([ts, spot, round(pnl, 2), 1 if est else 0])
        n += 1
        if pnl <= -c['sl']:
            close(c, ts, pnl, 'S')
        elif pnl >= c['tg']:
            close(c, ts, pnl, 'T')
        elif ts[:10] > c['by'] or (ts[:10] == c['by'] and ts[11:] >= ENTRY_FROM):
            close(c, ts, pnl, 'E')
    return n


def open_new(book, sig, chains, lots, tdays, now):
    """new calls from the signals of this run; the reason for opening nothing goes to book['note']"""
    today = now.date().isoformat()
    if sig.get('asof') != today:
        return 'nosignal', 0
    rows = [r for r in sig['rows'] if any(k == RULE for k, _ in r['sig']) and not (r['ban'] or r['doubt'])]
    if not rows:
        return 'nosignal', 0
    if len(rows) > PANIC:
        return 'panic', 0
    live = {c['s'] for c in book['calls'] if c['st'] == 'O'}
    left = min(MAX_DAY - sum(c['t'][:10] == today for c in book['calls']), MAX_OPEN - len(live))
    # a script that was closed or opened today is not opened again on the same day
    skip = live | {c['s'] for c in book['calls'] if today in (c['t'][:10], (c.get('xt') or '')[:10])}
    n = tried = 0
    early = near = False
    for r in sorted(rows, key=lambda r: -(r['iv'] / r['rv'] if r.get('rv') else 0)):
        if left <= 0:
            break
        ch = chains(r['s'])
        if r['s'] in skip or r['nl'] or not ch or not ch.get('spot'):
            continue
        at = dt.datetime.strptime(ch['t'], '%Y-%m-%d %H:%M').replace(tzinfo=IST)
        if ch['t'][:10] != today or ch['t'][11:] < ENTRY_FROM or now - at > dt.timedelta(minutes=90):
            early = True
            continue
        exp = dt.date.fromisoformat(ch['exp'])
        if sum(now.date() < d <= exp for d in tdays) < MIN_DAYS:
            near = True
            continue
        by = exit_day(now.date(), exp, tdays)
        tried += 1
        got = build(ch, r['iv'] / 100) if by else None
        if not got:
            continue
        legs, cr, w = got
        tg, sl, mx = levels(cr, w)
        c0 = cost([x[3] for x in legs], ch['spot'])
        rd = lambda x: round(x, 2)
        book['calls'].append({'id': '%s-%s' % (r['s'], today), 's': r['s'], 'rule': RULE, 't': ch['t'], 'spot': ch['spot'],
                              'iv': r['iv'], 'ivp': r['ivp'], 'rv': r['rv'], 'exp': ch['exp'], 'by': by.isoformat(),
                              'lot': (lots.get(r['s']) or {}).get('lot'), 'legs': legs, 'cr': rd(cr), 'w': rd(w),
                              'c0': rd(c0), 'tg': rd(tg), 'sl': rd(sl), 'mx': rd(mx), 'st': 'O', 'm': []})
        left -= 1
        n += 1
    return ('ok' if n else 'expiry' if near and not tried else 'early' if early and not tried else 'full' if left <= 0 else 'noprice' if tried else 'held'), n


def update(book, now):
    from build_analytics import load_iv, load_px
    from build_traps import trading_days
    cache = {}

    def chains(s):
        if s not in cache:
            cache[s] = read(os.path.join(CHAIN_DIR, safe(s) + '.json'))
        return cache[s]

    def ivs(s):
        d = (read(os.path.join(DATA, 'sym', safe(s) + '.json')) or {}).get('iv') or []
        return d[-1][1] / 100 if d and d[-1][1] else None

    marked = track(book, chains, ivs)
    sig = read(os.path.join(DATA, 'signals.json')) or {'rows': []}
    lots = (read(os.path.join(DATA, 'contracts.json')) or {}).get('c') or {}
    tdays = trading_days({'NIFTY': load_px().get('NIFTY') or []}, load_iv(), now.date())
    note, new = open_new(book, sig, chains, lots, tdays, now)
    book.update(updated=now.strftime('%Y-%m-%d %H:%M'), note=note, bt=BACKTEST,
                rule={'target': TARGET, 'stop': STOP, 'hold': HOLD, 'day': MAX_DAY, 'open': MAX_OPEN, 'panic': PANIC})
    return marked, new


# ---------------------------------------------------------------- private storage

def storage():
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SECRET_KEY')
    if not url or not key:
        return None
    from supabase import create_client
    st = create_client(url, key).storage
    if BUCKET not in [b.name for b in st.list_buckets()]:
        st.create_bucket(BUCKET, options={'public': False})   # no read rule yet = nobody can read it
    return st.from_(BUCKET)


def main():
    b = storage()
    if not b:
        print('paper calls: no Supabase secrets, skipped')
        return
    book = {'calls': []}
    # the record must never be lost: when the file exists but cannot be read, stop instead of starting a new one
    if any(f['name'] == FILE for f in b.list()):
        book = json.loads(b.download(FILE))
    marked, new = update(book, dt.datetime.now(IST))
    b.upload(FILE, json.dumps(book, separators=(',', ':')).encode(),
             {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('paper calls: %d updated, %d new, %d in the record' % (marked, new, len(book['calls'])))


if __name__ == '__main__':
    main()
