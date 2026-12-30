"""Live ATM IV of the MCX options (docs/mcxiv.html), a new reading every minute while MCX is open. Private, admin only.

Every commodity whose options trade on MCX is taken from Angel One's list (crude oil, natural gas, gold, silver, copper, zinc,
and the mini contracts). IV = average of the call and put IV (Black-76 on the future the option turns into, build_mcx_iv.py)
at the strike nearest to the future. When that strike has no fair price on both sides, one of the two next strikes is used and
the reading is marked F. No fair price at all: the last good reading stays, with its time, and nothing is saved.
A price is the middle of the best buyer and seller when they are close, else a trade of the last 10 minutes.

Month: the current expiry, and from KEEP - 1 days before it the next one, because IV of the last days jumps about.
Files in the private bucket 'owner', not in page_of_file (supabase/setup.sql part 11), so only the admin can read them:
  mcx_live.json       what the page shows: one row per commodity, written every minute
  mcx_live_hist.json  {"s": {name: {day: {"e": expiry, "x": next expiry, "r": {slot: [IV, next IV, straddle, future]}}}}}
  mcx_smile_<name>.json  {"r": {"day time": [future, days to expiry, ATM IV, {strike: call IV}, {strike: put IV}]}}: the strike-wise
                      table, one column per slot, like the sheets of KASHYAP's MCX AIO Excel
The old readings of that Excel (from February 2022) come in once through data/uploads/mcx_excel.json, which only the admin can put
there (button on the page). import_excel() adds them, never over a reading that is already saved, and then deletes the file.
The history cannot be made again: when a file exists but cannot be read, the run stops instead of starting a new one.
The Actions log is public: no price and no IV is printed.

Env: ANGEL_* and SUPABASE_* (GitHub Secrets). DRY_RUN=1: one round, saves nothing. FORCE=1: also outside MCX hours.
"""
import datetime as dt
import json
import math
import os
import sys
import time
from zoneinfo import ZoneInfo

import requests

from build_mcx_iv import MIN_LEFT, contracts, implied
from fetch_iv import IST, SCRIP_MASTER, Angel, parse_time

LIVE, HIST = 'mcx_live.json', 'mcx_live_hist.json'
SLOTS = ['%02d:30' % h for h in range(9, 23)] + ['23:25']
LATE = 15                       # minutes after its time in which a slot can still be saved
KEEP = 5                        # calendar days an expiry must still run to be the main one
ROUND, TICK = 60, 5             # seconds between two readings; minutes between two points of today's chart
MAX_RUN = 5.3 * 3600            # GitHub ends a job after 6 hours; the workflow then starts the next one
FRESH = 10                      # minutes: a trade older than this is not a price of now
SPREAD = 0.10                   # best seller - best buyer, at most this part of the middle
WINDOWS, YEAR, MIN_DAYS = (30, 60, 90, 120, 252), 252, 20
MOVE_DAYS = (2, 5, 10, 120)
UPLOAD = 'uploads/mcx_excel.json'
# strike steps of the Excel; a commodity that is not here takes every strike of the list
STEP = {'NATURALGAS': 10, 'NATGASMINI': 10, 'CRUDEOIL': 100, 'CRUDEOILM': 100, 'GOLD': 1000, 'GOLDM': 1000, 'SILVER': 1000, 'SILVERM': 1000, 'COPPER': 10}
WIDE = ('GOLD', 'SILVER')       # from 6 steps away only every fifth strike: those are the ones that trade
SIDE = 15                       # strikes on each side of the table
DRY, FORCE = bool(os.environ.get('DRY_RUN')), bool(os.environ.get('FORCE'))


def session_end(day):
    """MCX closes at 23:30, and at 23:55 while the US is on winter time"""
    summer = dt.datetime(day.year, day.month, day.day, 12, tzinfo=ZoneInfo('America/New_York')).dst()
    return dt.datetime.combine(day, dt.time(23, 30) if summer else dt.time(23, 55), tzinfo=IST)


def number(v):
    try:
        v = float(v)
        return v if math.isfinite(v) and v > 0 else None
    except (TypeError, ValueError):
        return None


def age(q, now):
    """minutes since the last trade, or None"""
    t = parse_time((q or {}).get('exchTradeTime') or (q or {}).get('lastTradeTime') or '')
    return None if not t else (now - t).total_seconds() / 60


def fair(q, now):
    """the price of one option now, or None"""
    if not q:
        return None
    side = lambda s: number((((q.get('depth') or {}).get(s) or [{}])[0] or {}).get('price'))
    bid, ask = side('buy'), side('sell')
    if bid and ask and bid <= ask and ask - bid <= max(SPREAD * (bid + ask) / 2, 0.15):
        return (bid + ask) / 2
    a = age(q, now)
    return number(q.get('ltp')) if a is not None and a <= FRESH and number(q.get('tradeVolume')) else None


def near(strikes, price):
    """[(strike, tokens)] of the three strikes nearest to the price. Angel's list may have the strikes in paise"""
    both = sorted(k for k, v in strikes.items() if len(v) == 2 and k > 0)
    if not both:
        return []
    sc = min((100, 1, 10000), key=lambda x: abs(math.log(both[len(both) // 2] / x / price)))
    return [(k / sc, strikes[k]) for k in sorted(both, key=lambda k: abs(k / sc - price))[:3]]


def ladder(name, strikes, price):
    """{'CE': [(strike, token)], 'PE': [...]}: calls from just below the future up, puts from just above it down"""
    both = [k for k, v in strikes.items() if v and k > 0]
    legs = near(strikes, price)
    if not legs:
        return {}
    ks = sorted(both)
    sc = min((100, 1, 10000), key=lambda x: abs(math.log(ks[len(ks) // 2] / x / price)))
    step = STEP.get(name)
    ks = [k for k in ks if not step or (k / sc) % step == 0]
    gap = step or min((b - a for a, b in zip(ks, ks[1:])), default=1) / sc
    if name.startswith(WIDE):
        ks = [k for k in ks if abs(k / sc - price) < 6 * gap or (k / sc) % (5 * gap) == 0]
    up = [k for k in ks if k / sc >= price - 2 * gap][:SIDE + 2]
    down = [k for k in ks if k / sc <= price + 2 * gap][-SIDE - 2:]
    return {cp: [(k / sc, strikes[k][cp]) for k in l if cp in strikes[k]] for cp, l in (('CE', up), ('PE', down))}


def smile(lad, quotes, price, expiry, now):
    """[{strike: call IV}, {strike: put IV}] of every strike with a fair price"""
    end = dt.datetime.combine(expiry, dt.time(23, 30), tzinfo=IST)
    t, out = max((end - now).total_seconds(), 3600) / (365 * 86400), []
    for cp in ('CE', 'PE'):
        m = {}
        for k, tok in lad.get(cp, []):
            px = fair(quotes.get(tok), now)
            iv = implied(cp, px, price, k, t) if px else None
            if iv:
                m['%g' % k if k < 1e5 else str(int(k))] = round(iv, 1)
        out.append(m)
    return out


def atm(legs, quotes, price, expiry, now):
    """{'iv', 'c', 'p', 'k', 'st', 'q'} at the nearest strike that has a fair call and put, or None"""
    end = dt.datetime.combine(expiry, dt.time(23, 30), tzinfo=IST)
    t = max((end - now).total_seconds(), 3600) / (365 * 86400)
    for i, (k, tok) in enumerate(legs):
        px = {cp: fair(quotes.get(tok[cp]), now) for cp in ('CE', 'PE')}
        if not all(px.values()):
            continue
        c, p = (implied(cp, px[cp], price, k, t) for cp in ('CE', 'PE'))
        if c and p and max(c, p) < 1.35 * min(c, p):          # the two sides disagree: one of the prices is old
            return {'iv': round((c + p) / 2, 2), 'c': round(c, 2), 'p': round(p, 2), 'k': k, 'st': round(px['CE'] + px['PE'], 2), 'q': 'F' if i else 'A'}
    return None


def months(rows, today):
    """{name: [(expiry, future's token, strikes)]}: the main expiry and, when there is one, the next"""
    out = {}
    for n in sorted({r['name'] for r in rows if r.get('instrumenttype') == 'OPTFUT'}):
        a = contracts(rows, {n}, today + dt.timedelta(days=KEEP - MIN_LEFT)).get(n)
        if a:
            b = contracts(rows, {n}, a[0] + dt.timedelta(days=1 - MIN_LEFT)).get(n)
            out[n] = [a] + ([b] if b else [])
    return out


# ---------------------------------------------------------------- history

def same(a, b):
    """the same expiry. The Excel counts the days to expiry by hand, so its date can be off by a day or two"""
    return bool(a and b) and abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) <= 3


def last_iv(days, today, expiry):
    """the last IV of this expiry on the last day before today that has one"""
    for d in sorted((d for d in days if d < today), reverse=True)[:7]:
        i = 0 if same(days[d].get('e'), expiry) else 1 if same(days[d].get('x'), expiry) else None
        v = [r[i] for _, r in sorted(days[d]['r'].items()) if r[i] is not None] if i is not None else []
        if v:
            return v[-1]
    return None


def stats(days, today, iv):
    """Min / Avg / Max from the first and last reading of each day, as in the Excel; IVP and IV Rank of one year.
    A window is also closed by the calendar, so months without readings do not pull in much older ones"""
    a = []
    for d in sorted(d for d in days if d < today):
        v = [r[0] for _, r in sorted(days[d]['r'].items()) if r[0] is not None]
        if v:
            a.append((d, v[0], v[-1]))
    since = lambda n: (dt.date.fromisoformat(today) - dt.timedelta(days=n)).isoformat()
    out = {'n': len(a), 'w': {}}
    for w in WINDOWS:
        l = [x for x in a[-w:] if x[0] >= since(366 if w == YEAR else round(1.7 * w))]
        if len(l) >= MIN_DAYS:
            v = [x for d in l for x in d[1:]] + ([iv] if iv else [])
            out['w'][w] = [min(v), round(sum(v) / len(v), 2), max(v), len(l)]
    y = [d[2] for d in a[-YEAR:] if d[0] >= since(366)]
    if len(y) >= MIN_DAYS and iv:
        lo, hi = min(y + [iv]), max(y + [iv])
        out['ivp'] = round(100 * sum(x < iv for x in y) / len(y), 2)
        out['ivrk'] = round(100 * (iv - lo) / (hi - lo), 2) if hi > lo else None
    return out


def movement(api, rows, names, today):
    """{name: [average (high - low) / close in % of the last 2, 5, 10, 120 days]} of the nearest future"""
    out = {}
    for n in names:
        fut = sorted((dt.datetime.strptime(r['expiry'], '%d%b%Y').date(), r['token']) for r in rows if r.get('instrumenttype') == 'FUTCOM' and r['name'] == n)
        fut = [t for e, t in fut if e >= today]
        if not fut:
            continue
        time.sleep(1)
        x = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
            'exchange': 'MCX', 'symboltoken': fut[0], 'interval': 'ONE_DAY',
            'fromdate': '%s 09:00' % (today - dt.timedelta(days=200)), 'todate': '%s 23:59' % today}, tries=2)
        m = [100 * (c[2] - c[3]) / c[4] for c in x.get('data') or [] if c[4] and c[0][:10] < today.isoformat() and dt.date.fromisoformat(c[0][:10]).weekday() < 5]
        # a contract without its older months has only a few days: no long average from them
        out[n] = [round(sum(m[-k:]) / k, 2) if len(m) >= (100 if k == 120 else k) else None for k in MOVE_DAYS]
        if out[n][3] is not None:
            out[n][3] = round(sum(m[-120:]) / len(m[-120:]), 2)
    return out


def with_history(r, hist, day):
    days = hist['s'].get(r['s'], {})
    return {**r, 'prev': last_iv(days, day, r['e']), 'nxp': last_iv(days, day, r['x']) if r.get('x') else None,
            'day': {s: v[0] for s, v in days.get(day, {}).get('r', {}).items()}, **stats(days, day, r.get('iv'))}


def slot_of(clock):
    m = int(clock[:2]) * 60 + int(clock[3:])
    return min(SLOTS, key=lambda s: abs(int(s[:2]) * 60 + int(s[3:]) - m))


def import_excel(data, hist, smiles):
    """add the readings of the Excel (tools/import_mcx_excel.py) to the history; returns how many are new"""
    added = 0
    ok = lambda m: {str(k): float(v) for k, v in m.items() if float(k) > 0 and 0 < float(v) < 400}
    for n, reads in data['s'].items():
        if not (n.isalnum() and n.isupper() and len(n) < 20):
            raise ValueError('commodity name')
        table, days = smiles.setdefault(n, {'r': {}})['r'], hist['s'].setdefault(n, {})
        for key, (price, left, iv, ce, pe) in sorted(reads.items()):
            day, clock = dt.datetime.strptime(key, '%Y-%m-%d %H:%M').date(), key[11:]
            if key not in table:
                table[key] = [float(price), left, iv, ok(ce), ok(pe)]
                added += 1
            if iv and 0 < iv < 400:
                e = (day + dt.timedelta(days=left)).isoformat() if left is not None else None
                r = days.setdefault(day.isoformat(), {'e': e, 'x': None, 'r': {}})
                if same(r['e'], e) or r['e'] == e:
                    r['r'].setdefault(slot_of(clock), [float(iv), None, None, float(price)])
    return added


# ---------------------------------------------------------------- one reading

class Board:
    def __init__(self, live, hist, smiles=None):
        self.hist = hist
        self.smiles = smiles if smiles is not None else {}
        self.changed = set()    # commodities whose strike table is not saved yet
        self.old = live or {}
        self.day = None
        self.rows, self.exp = {}, {}

    def new_day(self, today, exp, mv):
        same = (self.old.get('t') or '')[:10] == today.isoformat()
        was = {r['s']: r for r in self.old.get('rows') or []} if same else {}
        self.day, self.exp = today.isoformat(), exp
        self.rows = {}
        for n, m in exp.items():
            r = was.get(n) or {}
            e = m[0][0].isoformat()
            if r.get('e') != e:
                r = {}
            r.update(s=n, e=e, x=m[1][0].isoformat() if len(m) > 1 else None, mv=mv.get(n) or r.get('mv') or [None] * 4)
            r.setdefault('tk', [])
            self.rows[n] = r

    def read(self, api, now):
        """one round; returns how many commodities have a new IV"""
        futs = sorted({m[1] for l in self.exp.values() for m in l})
        fq = api.full({'MCX': futs})
        want, got = {}, 0
        for n, l in self.exp.items():
            for i, (e, ft, strikes) in enumerate(l):
                a, price = age(fq.get(ft), now), number((fq.get(ft) or {}).get('ltp'))
                # the next month's future trades less often: half an hour is fine, its own options decide
                if price and a is not None and a <= (30 if i else FRESH):
                    want[n, i] = (price, near(strikes, price), e)
        lads = {n: ladder(n, self.exp[n][0][2], w[0]) for (n, i), w in want.items() if not i}
        toks = sorted({t for _, legs, _ in want.values() for _, tk in legs for t in tk.values()} | {t for l in lads.values() for x in l.values() for _, t in x})
        oq = api.full({'MCX': toks}) if toks else {}
        clock = now.strftime('%H:%M')
        for n, r in self.rows.items():
            f = fq.get(self.exp[n][0][1]) or {}
            if (n, 0) in want:
                price, close = want[n, 0][0], number(f.get('close'))
                hi, lo = number(f.get('high')), number(f.get('low'))
                r.update(lp=price, pc=round(100 * (price / close - 1), 2) if close else None,
                         dm=round(100 * (hi - lo) / close, 2) if close and hi and lo else None,
                         oi=number(f.get('opnInterest')), vol=number(f.get('tradeVolume')), ft=clock)
                x = atm(want[n, 0][1], oq, price, want[n, 0][2], now)
                if x:
                    r.update(x, at=clock, sm=smile(lads[n], oq, price, want[n, 0][2], now))
                    r['bep'] = round(100 * x['st'] / price, 2)
                    got += 1
                    m = (now.hour * 60 + now.minute) // TICK * TICK
                    if r['tk'] and r['tk'][-1][0] == m:
                        r['tk'][-1][1] = x['iv']
                    else:
                        r['tk'].append([m, x['iv']])
            if (n, 1) in want:
                x = atm(want[n, 1][1], oq, want[n, 1][0], want[n, 1][2], now)
                if x:
                    r.update(nx=x['iv'], nxk=x['k'], nxq=x['q'], nxat=clock)
        return got

    def save_slot(self, now):
        """put the readings of this minute in the history when a slot is due; True when something is new"""
        m, new = now.hour * 60 + now.minute, False
        due = [s for s in SLOTS if 0 <= m - int(s[:2]) * 60 - int(s[3:]) <= LATE]
        for s in due:
            for n, r in self.rows.items():
                if r.get('at') != now.strftime('%H:%M'):          # only an IV read in this round
                    continue
                d = self.hist['s'].setdefault(n, {}).setdefault(self.day, {'e': r['e'], 'x': r['x'], 'r': {}})
                if s not in d['r']:
                    d['r'][s] = [r['iv'], r['nx'] if r.get('nxat') == r['at'] else None, r['st'], r['lp']]
                    new = True
                    left = (dt.date.fromisoformat(r['e']) - now.date()).days
                    self.smiles.setdefault(n, {'r': {}})['r']['%s %s' % (self.day, s)] = [r['lp'], left, r['iv'], *r['sm']]
                    self.changed.add(n)
        return new

    def page(self, now, is_open):
        out = [with_history(r, self.hist, self.day) for r in self.rows.values()]
        return {'v': 1, 't': now.strftime('%Y-%m-%d %H:%M:%S'), 'open': is_open, 'end': session_end(now.date()).strftime('%H:%M'), 'slots': SLOTS, 'rows': out}


# ---------------------------------------------------------------- run

def bucket(name='owner'):
    from supabase import create_client
    return create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SECRET_KEY']).storage.from_(name)


def load(b):
    there = {f['name'] for f in b.list('', {'limit': 1000})}
    get = lambda n: json.loads(b.download(n)) if n in there else None
    hist = get(HIST) or {'v': 1, 's': {}}
    return get(LIVE), hist, {n[10:-5]: get(n) for n in there if n.startswith('mcx_smile_')}


def take_upload(b, live, hist, smiles):
    """the Excel readings the admin has put in data/uploads/, if any. The file goes only after everything is saved"""
    d = bucket('data')
    if not any(f['name'] == UPLOAD.split('/')[1] for f in d.list('uploads', {'limit': 100})):
        return
    data = json.loads(d.download(UPLOAD))
    print('mcx live: readings added from the Excel:', import_excel(data, hist, smiles))
    if DRY:
        return
    for n in data['s']:
        put(b, 'mcx_smile_%s.json' % n, smiles[n])
    put(b, HIST, hist)
    if live and live.get('rows'):              # the page shows the new history at once, also while MCX is shut
        live['rows'] = [with_history({k: v for k, v in r.items() if k not in ('ivp', 'ivrk', 'w', 'n')}, hist, live['t'][:10]) for r in live['rows']]
        put(b, LIVE, live)
    d.remove([UPLOAD])


def put(b, name, data):
    b.upload(name, json.dumps(data, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})


def main():
    began, now = time.monotonic(), dt.datetime.now(IST)
    b = bucket()
    live, hist, smiles = load(b)
    take_upload(b, live, hist, smiles)
    start = now.replace(hour=9, minute=0, second=0, microsecond=0)
    if not FORCE and (now.weekday() > 4 or now >= session_end(now.date())):
        print('mcx live: MCX is shut'); return
    if not FORCE and now < start:
        if (start - now).total_seconds() > 3600:
            print('mcx live: too early'); return
        time.sleep((start - now).total_seconds() + 5)
    now = dt.datetime.now(IST)
    api = Angel()
    api.login()
    rows = [r for r in requests.get(SCRIP_MASTER, timeout=120).json() if r.get('exch_seg') == 'MCX']
    exp = months(rows, now.date())
    if not exp:
        raise RuntimeError('no MCX options in the list of Angel One')
    board = Board(live, hist, smiles)
    board.new_day(now.date(), exp, movement(api, rows, exp, now.date()))
    print('mcx live: commodities', ', '.join(exp))
    dirty, traded, bad, rounds = False, False, 0, 0
    while True:
        t0, now = time.monotonic(), dt.datetime.now(IST)
        is_open = now < session_end(now.date()) and now.date().isoformat() == board.day
        if not is_open and not FORCE:
            break
        try:
            got = board.read(api, now)
            traded = traded or got > 0
            dirty = board.save_slot(now) or dirty
            if not DRY:
                if dirty:                      # the history first: it cannot be made again
                    put(b, HIST, board.hist)
                    dirty = False
                for n in sorted(board.changed):
                    put(b, 'mcx_smile_%s.json' % n, board.smiles[n])
                    board.changed.discard(n)
                if traded:                     # before the first trade, and on a holiday, the last day stays on the page
                    put(b, LIVE, board.page(now, True))
            bad = 0
            rounds += 1
            if rounds % 15 == 1:
                print('mcx live: %s, new IV of %d of %d' % (now.strftime('%H:%M'), got, len(exp)))
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('mcx live: round failed', type(e).__name__)
            if bad % 5 == 0:                   # Angel ends a login at night or when it likes: log in again
                b = bucket()
                api.login()
            if bad >= 20:
                raise
        if DRY:
            return
        if not traded and now.hour * 60 + now.minute > 17 * 60 + 45 and not FORCE:
            print('mcx live: no trade today, holiday'); return
        if time.monotonic() - began > MAX_RUN:
            print('mcx live: the next run goes on'); break
        time.sleep(max(5, ROUND - (time.monotonic() - t0)))
    now = dt.datetime.now(IST)
    if dirty:
        put(b, HIST, board.hist)
    for n in sorted(board.changed):
        put(b, 'mcx_smile_%s.json' % n, board.smiles[n])
    if traded and now >= session_end(now.date()):
        put(b, LIVE, board.page(now, False))


if __name__ == '__main__':
    sys.exit(main())
