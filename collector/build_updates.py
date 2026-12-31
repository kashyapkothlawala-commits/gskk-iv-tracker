"""Business Update Alert page (docs/updates.html): stocks that publish sales, loans, production ... in the first days of a
quarter, or of every month (car makers and a few others), when the next update is expected, and what IV, movement and zigzag
did on days 1 to 10 after every past one.

Source: the filing days in data/business_updates.csv (business_updates.py) and the daily history of build_history.py
(NSE files). No exchange publishes these days ahead, so the next one is an estimate from the last six quarters.
Result: business_updates.json in the private bucket 'owner' (admin, and the members with the "Business Update Alert" tick,
supabase/setup.sql part 11). Runs after build_history.py, and when results_live.py finds a new update.
The evening before a stock's first expected day one Telegram message goes to the admin.
  python collector/build_updates.py [folder with the yearly csv.gz files]     writes docs/data/business_updates.json instead
The repo and its Actions logs are public: print counts only.
"""
import bisect
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import business_updates as U  # noqa: E402
import paper_calls as P  # noqa: E402
from build_analytics import dump  # noqa: E402

FILE = 'business_updates.json'
FIRST = 2018                        # first quarter shown; the option test starts here too
TILL = 10                           # calendar days of the quarter that are looked at (longer when the update came later)
STEP = 0.015                        # zigzag: price step of 1.5 %, as on the Zigzag page
BIG = 4                             # % move of one day that counts as big

# tools/backtest_updates.py, NSE's real option closes, after costs, % of the premium: ATM call + put bought at the close before the
# first expected day and sold at the close of the day that knew the update. [2018-22, 2023-26]; each [trades, won %, average %, middle %]
# same = the same days and the same length in stocks without such updates
STATS = {'sales': [[48, 44, 9.2, -1.9], [108, 46, 8.9, -1.6]], 'same': [[202, 22, -3.0, -6.0], [976, 34, -0.6, -4.5]],
         'bank': [[11, 27, -0.6, -5.4], [141, 41, 2.7, -2.1]], 'rest': [[77, 25, -1.8, -5.2], [146, 29, 1.4, -4.5]],
         'auto': [[346, 18, -4.4, -5.9], [313, 26, -2.7, -5.3]]}


# ---------------------------------------------------------------- one stock

def walk(days, pc):
    """zigzag of days = [(o, h, l, c)] with a hedge every 1.5 %: [(hedges against the last direction, all hedges)] per day"""
    anchor, side, out = pc, 0, []
    for o, h, l, c in days:
        zz = hd = 0
        for x in (o, l, h, c) if c >= o else (o, h, l, c):
            while True:
                m = 1 if x >= anchor * (1 + STEP) else -1 if x <= anchor * (1 - STEP) else 0
                if not m:
                    break
                anchor *= 1 + m * STEP
                hd += 1
                zz += bool(side and m != side)
                side = m
        out.append((zz, hd))
    return out


def window(rows, pos, month, till):
    """[day, move %, range %, IV, zigzag, hedges] from the last trading day of the month before to the day till; rows of one stock"""
    a = bisect.bisect_left(pos, month + '-01')
    b = bisect.bisect_right(pos, till)
    if a < 1 or b <= a:
        return None
    part = rows[a - 1:b]
    if any(not r['c'] or not r['pc'] or not r['o'] or not 0.72 < r['o'] / r['pc'] < 1.35 for r in part):
        return None                                      # split, bonus or demerger
    zz = [(0, 0)] + walk([(r['o'], r['h'] or r['c'], r['l'] or r['c'], r['c']) for r in part[1:]], part[0]['c'])
    out = []
    for r, (z, h) in zip(part, zz):
        iv = r['iv1'] if r['e1'][:7] == month else r['iv2'] if r['e2'][:7] == month else None      # always the same expiry
        out.append([r['d'], round(100 * (r['c'] / r['pc'] - 1), 2), round(100 * (max(r['h'] or r['c'], r['pc']) - min(r['l'] or r['c'], r['pc'])) / r['c'], 2),
                    round(iv, 1) if iv else None, z, h])
    return out


def mean(v):
    v = [x for x in v if x is not None]
    return round(sum(v) / len(v), 2) if v else None


def stock(rows, times, tdays, today, monthly=False):
    """past updates of one stock (each quarter, or each month) and their averages"""
    pos = [r['d'] for r in rows]
    by = {t.strftime('%Y-%m'): t for t in times}
    hist, quiet = [], []
    for y in range(FIRST, today.year + 1):
        for m in range(1, 13):
            key = '%d-%02d' % (y, m)
            end = '%s-%02d' % (key, TILL)
            if (monthly or m in U.QUARTER) and key in by:
                i = U.reaction(by[key], tdays)
                day = tdays[i] if i < len(tdays) else None
                w = window(rows, pos, key, max(end, day or end))
                k = next((j for j, r in enumerate(w or []) if r[0] == day and j), None)
                if k:
                    hist.append({'q': key, 'f': by[key].strftime('%Y-%m-%d %H:%M'), 'k': k, 'w': w})
            elif m % 3 == 0 and not monthly:                             # March, June ...: no update and no result, the usual state of the stock
                w = window(rows, pos, key, end)
                if w and len(w) > 4:
                    quiet.append(w)
    o = {'h': hist[::-1], 'n': len(hist)}
    if hist:
        mv = [x['w'][x['k']][1] for x in hist]
        iv = lambda x, j: x['w'][j][3]
        ch = lambda x, a, b: 100 * (iv(x, b) / iv(x, a) - 1) if iv(x, a) and iv(x, b) else None
        o.update(mv=mean([abs(v) for v in mv]), up=sum(v > 0 for v in mv), mx=max(mv, key=abs), big=sum(abs(v) >= BIG for v in mv),
                 ivb=mean([ch(x, 0, x['k'] - 1) for x in hist if x['k'] > 1]), iva=mean([ch(x, x['k'] - 1, x['k']) for x in hist]),
                 zz=mean([sum(r[4] for r in x['w']) for x in hist]), rg=mean([r[2] for x in hist for r in x['w'][1:]]))
    if hist and monthly:                                 # no quiet month to compare with: the other days of the same windows
        other = [r for x in hist for j, r in enumerate(x['w']) if j and j != x['k']]
        o.update(um=mean([abs(r[1]) for r in other]), ur=mean([r[2] for r in other]))
    if quiet:
        o.update(um=mean([abs(r[1]) for w in quiet for r in w[1:]]), uz=mean([sum(r[4] for r in w) for w in quiet]), ur=mean([r[2] for w in quiet for r in w[1:]]))
    return o


def build(raw, off, now):
    from build_decay import calendar
    today = now.date()
    known = sorted({r['d'] for r in raw})
    asof = known[-1]
    tdays = calendar(known, off, (today + dt.timedelta(130)).isoformat())
    trade = next(d for d in tdays if d > asof)
    by = {}
    for r in raw:
        by.setdefault(r['s'], []).append(r)
    out = []
    for (s, k), times in sorted(U.load().items()):
        monthly = U.is_monthly(s, k)
        rows = by.get(s)
        if not rows or rows[-1]['d'] < known[-5:][0] or not U.active(times, today, monthly):
            continue
        use = times if monthly else [t for t in times if t.month in U.QUARTER]
        o = {'s': s, 'k': k, 'ev': 'M' if monthly else 'Q', 'last': times[-1].strftime('%Y-%m-%d %H:%M')}
        month = U.next_month(use, today, monthly)
        e = U.expect(use, month, tdays)
        if e:
            o['e'] = [e['first'], e['usual'], e['last'], e['eve']]
        else:
            o['m'] = month
        o.update(stock(rows, times, tdays, today, monthly))
        out.append(o)
    return {'t': now.strftime('%Y-%m-%d %H:%M'), 'asof': asof, 'trade': trade, 'q': out, 'stats': STATS, 'big': BIG}


def notice(d):
    """Telegram text for the next trading day, or ''"""
    eve = sorted((r['s'], r['k']) for r in d['q'] if r.get('e') and r['e'][3] == d['trade'])
    if not eve:
        return ''
    day = '-'.join(d['trade'].split('-')[::-1])
    text = ['📅 <b>Business update alert</b>', 'After the close of %s these can publish their numbers (estimate from past quarters):' % day]
    for k, name in U.TYPES.items():
        ss = [s for s, x in eve if x == k]
        if ss:
            text.append('<b>%s</b>: %s' % (name.capitalize(), ', '.join(s.replace('&', '&amp;') for s in ss)))
    return '\n'.join(text + ['Check open option positions before that close.'])


# ---------------------------------------------------------------- input and output

COLS = ('o', 'h', 'l', 'c', 'pc', 'iv1', 'iv2')


def read(blob):
    import csv
    import gzip
    import io
    for r in csv.DictReader(io.StringIO(gzip.decompress(blob).decode())):
        yield r


def main():
    from build_history import join_names, renames
    now = dt.datetime.now(P.IST)
    local = sys.argv[1] if len(sys.argv) > 1 else None
    b = None if local else P.storage()
    if not local and not b:
        print('business updates: no Supabase secrets, skipped')
        return
    have = set(os.listdir(local)) if local else {f['name'] for f in b.list('history_raw', {'limit': 1000})}
    want, rows = {s for s, _ in U.load()}, []
    for y in range(FIRST - 1, now.year + 1):
        name = '%d.csv.gz' % y
        if name in have:
            rows += read(open(os.path.join(local, name), 'rb').read() if local else b.download('history_raw/' + name))
    if not rows:
        raise SystemExit('business updates: no history yet, run "F&O history since 2008" first')
    new, raw = join_names(rows, renames()), []
    for r in rows:
        s = new.get(r['s'], r['s'])
        if s in want:
            raw.append({'d': r['d'], 's': s, 'e1': r['e1'], 'e2': r['e2'], **{k: float(r[k]) if r[k] else None for k in COLS}})
    if local:
        off = set()
    else:
        import strategy_calls
        off = strategy_calls.holidays(now)
    d = build(raw, off, now)
    if local:
        dump(FILE, d)
    else:
        old = json.loads(b.download(FILE)) if any(f['name'] == FILE for f in b.list('', {'limit': 1000})) else {}
        d['told'] = old.get('told')
        text = notice(d)
        if text and d['told'] != d['trade'] and d['trade'] >= now.date().isoformat():
            from results_live import telegram
            if telegram(text):
                d['told'] = d['trade']
        b.upload(FILE, json.dumps(d, separators=(',', ':')).encode(), {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    print('business updates: %d scripts, %d past updates, prices till %s' % (len(d['q']), sum(r['n'] for r in d['q']), d['asof']))


if __name__ == '__main__':
    main()
