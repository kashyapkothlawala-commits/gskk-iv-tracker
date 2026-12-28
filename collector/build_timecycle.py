"""Time Cycle page (docs/timecycle.html): the daily moves of every script since 2011, so the page can work out any
date range, move % and direction by itself.

Writes two files to the private Supabase bucket 'owner' (admin, and the members the admin allows: supabase/setup.sql part 11):
  time_cycle.json  {"v": version, "asof", ...}   small, read on every visit. "w" = the coming weeks that went the same way in
                   most years (build_mcx.seasons), made new every day for docs/ganndates.html
  time_cycle.bin   gzip: uint32 length of the JSON head, the head {"days": [...], "s": [[script, first day, days], ...]},
                   then int16 blocks (every script's closes, then highs, then lows), each value = move from the previous
                   close in 0.01 %. NONE = no candle that day. Browsers keep it until the version changes.
The big file is sent once a week (or when the script list changes, or with FORCE=1), because one new day does not
change a 15-year picture.

data/price_breaks.csv lists ex-dates of splits, bonuses, demergers and rights. On these days a gap of 8 %+ is not a
move of the market, so that day is counted from its open.
"""
import csv, datetime as dt, gzip, json, os, re, struct, sys, time

import numpy as np

from build_analytics import load_px, split_adjust

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BREAKS = os.path.join(ROOT, 'data', 'price_breaks.csv')
META, FILE = 'time_cycle.json', 'time_cycle.bin'
NONE = -32768
GAP = 0.08                      # a smaller gap on an ex-date is left as it is
STOP = 12                       # after a trading stop (or missing days) this long, the first day counts from its open
WEEK = 7
ACTION = re.compile(r'split|sub-?division|bonus|de-?merg|spin.?off|hive.?off|rights|arrangement|reduction|consolidation', re.I)


def load_breaks():
    if not os.path.exists(BREAKS):
        return {}
    with open(BREAKS) as f:
        return {(r['symbol'], r['date']): r['purpose'] for r in csv.DictReader(f)}


def fetch_breaks(known, today, names):
    """add the last three weeks' ex-dates from NSE; the old list is kept when NSE does not answer"""
    from fetch_results import get, nse_session, pdate
    a, b = (today - dt.timedelta(days=21)).strftime('%d-%m-%Y'), today.strftime('%d-%m-%Y')
    rows = get(nse_session(), 'https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=%s&to_date=%s' % (a, b))
    new = 0
    for r in rows if isinstance(rows, list) else rows.get('data') or []:
        s, what, day = (r.get('symbol') or '').strip().upper(), ' '.join((r.get('subject') or '').split()), pdate(r.get('exDate') or '')
        if s in names and day and ACTION.search(what) and (s, day.isoformat()) not in known:
            known[(s, day.isoformat())] = what
            new += 1
    if new:
        with open(BREAKS, 'w', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['symbol', 'date', 'purpose'])
            w.writerows([s, d, p] for (s, d), p in sorted(known.items()))
    print('time cycle: %d new ex-dates' % new)


def moves(rows, ex):
    """[(day, close, high, low)] in % from the previous close; ex = ex-dates of this script"""
    out, prev, last = [], None, None
    for r in split_adjust(rows):
        d, o, h, l, c = r[:5]
        if prev:
            base = prev
            stop = (dt.date.fromisoformat(d) - dt.date.fromisoformat(last)).days > STOP
            if o and (stop or d in ex and abs(o / prev - 1) > GAP):
                base = o
            h, l = max(h or c, c), min(l or c, c)
            if d in ex and abs(c / base - 1) > 0.3:       # still not the market: no opening price in new shares that day
                base = h = l = c
            out.append((d, 100 * (c / base - 1), 100 * (h / base - 1), 100 * (l / base - 1)))
        prev, last = c, d
    return out


def all_moves(px, breaks):
    ex = {}
    for s, d in breaks:
        ex.setdefault(s, set()).add(d)
    return {s: moves(rows, ex.get(s, ())) for s, rows in sorted(px.items())}


def weeks(data, today):
    """{script: seasons()} of the scripts that have such a week"""
    from build_mcx import seasons           # build_mcx imports this file
    out = {s: seasons(m, today) for s, m in data.items() if len(m) > 20}
    return {s: w for s, w in out.items() if w}


def pack_moves(data):
    """(gzip file, its head) from {script: moves()}. Also used by build_mcx.py"""
    data = {s: m for s, m in data.items() if len(m) > 20}
    days = sorted({x[0] for m in data.values() for x in m})
    pos = {d: i for i, d in enumerate(days)}
    head, blocks = {'days': days, 's': []}, ([], [], [])
    for s, m in data.items():
        a, n = pos[m[0][0]], pos[m[-1][0]] - pos[m[0][0]] + 1
        head['s'].append([s, a, n])
        idx = np.array([pos[x[0]] - a for x in m])
        for k in range(3):
            v = np.full(n, NONE, dtype='<i2')
            v[idx] = np.clip(np.round(np.array([x[k + 1] for x in m]) * 100), -9999, 32767)
            blocks[k].append(v)
    h = json.dumps(head, separators=(',', ':')).encode()
    h += b' ' * (-(4 + len(h)) % 2)             # the numbers start at an even byte
    raw = struct.pack('<I', len(h)) + h + b''.join(v.tobytes() for b in blocks for v in b)
    return gzip.compress(raw, 9, mtime=0), head


def main():
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    px = load_px()
    breaks = load_breaks()
    try:
        fetch_breaks(breaks, today, px)
    except Exception as e:  # noqa: BLE001
        print('time cycle: ex-dates not read from NSE', type(e).__name__)
    from paper_calls import storage
    b = storage()
    if not b:
        print('time cycle: no Supabase secrets, skipped')
        return
    send_meta = lambda x: b.upload(META, json.dumps(x, separators=(',', ':')).encode(),
                                   {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
    old = {}
    if any(f['name'] == META for f in b.list()):
        old = json.loads(b.download(META))
    data = all_moves(px, breaks)
    blob, head = pack_moves(data)
    wk = weeks(data, today)
    names = [s[0] for s in head['s']]
    age = (today - dt.date.fromisoformat(old['asof'])).days if old.get('asof') else 999
    if not os.environ.get('FORCE') and 'gann' not in old and age < WEEK and old.get('names') == names and old.get('breaks') == len(breaks):
        send_meta({**old, 'w': wk, 'wasof': head['days'][-1]})
        print('time cycle: %d days old, kept; %d scripts with a seasonal week' % (age, len(wk)))
        return
    b.upload(FILE, blob, {'content-type': 'application/octet-stream', 'upsert': 'true', 'cache-control': '0'})
    send_meta({'v': int(time.time()), 'asof': head['days'][-1], 'names': names, 'breaks': len(breaks), 'w': wk, 'wasof': head['days'][-1]})
    since = sorted((head['days'][a], s) for s, a, n in head['s'])
    print('time cycle: %d scripts, %s to %s, %.1f MB, %d scripts from 2011' % (
        len(names), head['days'][0], head['days'][-1], len(blob) / 1e6, sum(d < '2012' for d, _ in since)))
    # a day of 25 %+ that is not in the ex-date list is worth a look: it may be a demerger NSE names differently
    for s, rows in sorted(px.items()):
        for d, c, _, _ in moves(rows, {x for y, x in breaks if y == s}):
            if abs(c) >= 25:
                print('big day', s, d, '%.0f%%' % c)


if __name__ == '__main__':
    sys.exit(main())
