"""F&O History page (docs/history.html): IV, movement and jodi of every stock that was in F&O since January 2008,
also those that left, from NSE's daily files (history_days.py works out one line per stock and day).

Private Supabase bucket 'owner' (admin, and the members the admin allows: "F&O History" tick on the Admin page):
  history_raw/2008.csv.gz ...  every line of a year, so NSE is asked only once for a day        (admin only)
  history/s/<SCRIPT>.json.gz   one script, all days up to 'base'                                (members with the right)
  history/now.json.gz          the days after 'base', all scripts                               (members with the right)
  history/index.json.gz        list of scripts, when each was in F&O, averages per year         (members with the right)
  iv_cycle.json, .bin          IV Cycle on ganndates.html (build_ivcycle.py)                   ("W.D. Gann Levels" right)
  history/xl/*.xlsx            the whole table as Excel: IV, jodi and movement                  (right + download right)

A normal run fetches the missing days and rewrites only this year's raw file, now.json and the index. Once a month (or
with FULL=1) everything is packed again. The first run downloads every day since 2008 (about 40 minutes); each finished
year is saved, so a stopped run goes on where it was.
  python collector/build_history.py [folder]     with a folder the files are written there instead of Supabase
"""
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import history_days as H

FIRST = 2008
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SWITCH = 5                       # trading days before expiry when the main IV / jodi moves to the next month (as in the Excel)
LAST = 2                         # with so few days left this month's IV jumps too much to stand in for the next month's
GAP = 45                         # calendar days out of F&O that count as leaving and coming back
SPLITS = (1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100)
FIELDS = ['d', 'c', 'mv', 'ch', 'iv', 'jp', 'm', 'iv1', 'k1', 'j1', 'iv2', 'k2', 'j2', 'e', 'x']
BREAKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'price_breaks.csv')
# demergers, rights and unusual bonus ratios that price_breaks.csv does not have (stocks that left F&O, days before 2011)
OLD_BREAKS = [('SCI', '2008-10-29'), ('DIVISLAB', '2009-07-30'), ('CGPOWER', '2010-03-08'), ('GRASIM', '2010-05-26'),
              ('TRIVENI', '2011-05-03'), ('KTKBANK', '2016-10-24'), ('SINTEX', '2017-05-25'), ('RELCAPITAL', '2017-09-05'),
              ('CESC', '2018-10-30'), ('CENTURYTEX', '2019-10-11'), ('M&MFIN', '2020-07-22'), ('PEL', '2022-08-30'),
              ('BERGEPAINT', '2023-09-22')]
# ISINs differ and no plain rename in NSE's list, or one name used by two companies: decided by hand
NOT_SAME = {('BAJAJAUTO', 'BAJAJ-AUTO')}


# ---------------------------------------------------------------- storage

class Folder:
    def __init__(self, root):
        self.root = root

    def get(self, name):
        p = os.path.join(self.root, name)
        return open(p, 'rb').read() if os.path.exists(p) else None

    def put(self, name, blob):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f:
            f.write(blob)

    def drop(self, names):
        for n in names:
            if os.path.exists(os.path.join(self.root, n)):
                os.remove(os.path.join(self.root, n))


class Bucket:
    def __init__(self, b):
        self.b, self.names = b, {}

    def has(self, name):
        folder, file = name.rsplit('/', 1)
        if folder not in self.names:
            self.names[folder] = {f['name'] for f in self.b.list(folder, {'limit': 1000})}
        return file in self.names[folder]

    def get(self, name):
        if not self.has(name):       # so that a failed download is never taken for "no such file"
            return None
        return self.retry(lambda: self.b.download(name))

    def put(self, name, blob):
        kind = 'application/octet-stream' if not name.endswith('.xlsx') else \
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        self.retry(lambda: self.b.upload(name, blob, {'content-type': kind, 'upsert': 'true', 'cache-control': '0'}))

    def drop(self, names):
        self.retry(lambda: self.b.remove(names))

    @staticmethod
    def retry(fn):
        for i in range(6):
            try:
                return fn()
            except Exception as e:  # noqa: BLE001
                if i == 5:
                    raise
                print('history: retry', type(e).__name__)
                time.sleep(2 * (i + 1))


def packj(obj):
    return gzip.compress(json.dumps(obj, separators=(',', ':')).encode(), 9, mtime=0)


# ---------------------------------------------------------------- raw lines

def read_raw(blob):
    out = []
    for r in csv.DictReader(io.StringIO(gzip.decompress(blob).decode())):
        for k in H.COLS:
            if k not in ('d', 's', 'isin', 'e1', 'e2'):
                r[k] = float(r[k]) if r[k] else None
        out.append(r)
    return out


def write_raw(rows):
    f = io.StringIO()
    w = csv.writer(f, lineterminator='\n')
    w.writerow(H.COLS)
    for r in rows:
        w.writerow([('%.2f' % r[k]).rstrip('0').rstrip('.') if isinstance(r[k], float) else r[k] for k in H.COLS])
    return gzip.compress(f.getvalue().encode(), 9, mtime=0)


def one_day(d):
    fo = H.fetch('fo', d)
    if not fo:
        return d, None
    cm = H.fetch('cm', d)
    if not cm:
        raise RuntimeError('option file without a share file: %s' % d)
    return d, (cm, fo)


def work(job):
    d, (cm, fo) = job
    return [dict(zip(H.COLS, r)) for r in H.rows(d, cm, fo)]


def fetch_days(a, b):
    """lines of all trading days from a to b"""
    days = [a + dt.timedelta(i) for i in range((b - a).days + 1)]
    out = []
    with ThreadPoolExecutor(6) as net, ProcessPoolExecutor() as cpu:
        for i in range(0, len(days), 60):          # in pieces, so the files do not pile up in memory
            got = [x for x in net.map(one_day, days[i:i + 60]) if x[1]]
            for r in cpu.map(work, got):
                out += r
    return out


def update_raw(store, today):
    """{year: lines}, only the years that were read or changed; downloads what is missing"""
    raw = {}
    for y in range(FIRST, today.year + 1):
        name = 'history_raw/%d.csv.gz' % y
        blob = store.get(name) if y >= today.year - 1 or not store.get_done(y) else None
        if blob is None and store.get_done(y):
            continue
        rows = read_raw(blob) if blob else []
        a = dt.date.fromisoformat(rows[-1]['d']) + dt.timedelta(1) if rows else dt.date(y, 1, 1)
        b = min(today, dt.date(y, 12, 31))
        new = fetch_days(a, b) if a <= b else []
        if new:
            rows += new
            store.put(name, write_raw(rows))
            print('history: %d, %d new lines up to %s' % (y, len(new), rows[-1]['d']), flush=True)
        raw[y] = rows
    return raw


# ---------------------------------------------------------------- one script through its renames

def renames():
    """[(old, new, day)] from NSE's list of symbol changes"""
    import urllib.request
    req = urllib.request.Request(H.URL + 'equities/symbolchange.csv', headers={'User-Agent': 'Mozilla/5.0'})
    for i in range(5):
        try:
            txt = urllib.request.urlopen(req, timeout=60).read().decode('utf-8', 'replace')
            break
        except OSError:
            if i == 4:
                raise
            time.sleep(3 * (i + 1))
    out = []
    for r in csv.reader(io.StringIO(txt)):
        if len(r) >= 4 and re.match(r'\d\d-[A-Z]{3}-\d{4}$', r[-1].strip()):
            out.append((r[-3].strip(), r[-2].strip(), dt.datetime.strptime(r[-1].strip().title(), '%d-%b-%Y').date().isoformat()))
    return out


def join_names(rows, changes):
    """{symbol: the newest symbol of the same company}: same ISIN, or a change in NSE's list while both were in F&O"""
    seen, isin = {}, defaultdict(set)
    for r in rows:
        a = seen.setdefault(r['s'], [r['d'], r['d']])
        a[0], a[1] = min(a[0], r['d']), max(a[1], r['d'])
        if r['isin']:
            isin[r['isin']].add(r['s'])
    up = {s: s for s in seen}

    def find(s):
        while up[s] != s:
            s = up[s]
        return s

    def join(a, b, why):
        a, b = sorted((find(a), find(b)), key=lambda s: seen[s][1])
        if a == b or (a, b) in NOT_SAME:
            return
        if seen[a][1] >= seen[b][0]:                    # both traded at the same time = two companies
            print('history: not joined (%s): %s %s, %s %s' % (why, a, seen[a], b, seen[b]))
            return
        up[a] = b
        seen[b] = [min(seen[a][0], seen[b][0]), seen[b][1]]
    step = {}
    for old, new, day in changes:
        step.setdefault(old, []).append((day, new))
    for s in sorted(seen, key=lambda s: seen[s][0]):     # follow the chain: the name between may never have been in F&O
        at, day, n = s, seen[s][1], 0
        while n < 6:
            nxt = sorted(x for x in step.get(at, ()) if x[0] > day or (n == 0 and x[0] >= seen[s][1]))
            if not nxt:
                break
            day, at = nxt[0]
            n += 1
            if at in seen and seen[at][0] >= min(day, seen[at][0]) and at != s:
                join(s, at, 'renamed')
                break
    for i, names in isin.items():
        names = sorted(names, key=lambda s: seen[s][1])
        for a, b in zip(names, names[1:]):
            join(a, b, i)
    return {s: find(s) for s in seen}


# ---------------------------------------------------------------- the numbers of the page

def ratio(prev, op):
    """new shares per old share when the price fell like a split or bonus"""
    if not prev or not op or prev / op < 1 / 0.7:
        return 1
    f = min(SPLITS, key=lambda x: abs(x / (prev / op) - 1))
    return f if abs(f / (prev / op) - 1) < 0.09 else 1


def series(rows, tdays, ex=()):
    """the days of one script (rows oldest first) as columns FIELDS.
    mv = true range in % of the close, as on the Movement sheet. ch = change from the last close.
    ex = ex-dates of demergers and rights: with a gap of 8 %+ that day counts from its open.
    x = 1: only the call or the put traded, the other is worked out from the future (history_days.py).
    iv, jp = main IV and jodi %: current month (m = 1), and the next month (m = 2) in the last days before expiry."""
    out, pos = [], {d: i for i, d in enumerate(tdays)}
    for r in rows:
        prev = r['pc'] or None
        if prev and r['o']:
            prev /= ratio(prev, r['o'])
            if r['d'] in ex and abs(r['o'] / prev - 1) > 0.08:
                prev = r['o']
        o, h, l, c = r['o'] or r['c'], r['h'] or r['c'], r['l'] or r['c'], r['c']
        mv = ch = None
        if prev:
            mv, ch = 100 * (max(h, prev) - min(l, prev)) / c, 100 * (c / prev - 1)
            if r['d'] in ex and abs(ch) > 30:         # the whole day still shows prices from before the demerger
                mv = ch = None
        elif h > l:
            mv = 100 * (h - l) / c
        j1, j2 = (r['ce1'] + r['pe1'] if r['k1'] else None), (r['ce2'] + r['pe2'] if r['k2'] else None)
        e = r['e1']
        if not e:
            left = 0
        elif e in pos:
            left = pos[e] - pos[r['d']]
        else:
            left = sum(1 for i in range(1, (dt.date.fromisoformat(e) - dt.date.fromisoformat(r['d'])).days + 1)
                       if (dt.date.fromisoformat(r['d']) + dt.timedelta(i)).weekday() < 5)
        m = 2 if left <= SWITCH and (j2 or left <= LAST) else 1
        iv, j = (r['iv2'], j2) if m == 2 else (r['iv1'], j1)
        q = lambda v, n=2: None if v is None else round(v, n)
        out.append([r['d'], q(c), q(mv), q(ch), q(iv, 1), q(100 * j / c) if j else None, m if j else None,
                    q(r['iv1'], 1) if left > 0 else None, r['k1'], q(j1), q(r['iv2'], 1), r['k2'], q(j2), e, (r['x2'] if m == 2 else r['x1']) if j else None])
    return out


def ex_dates():
    out = defaultdict(set)
    with open(BREAKS) as f:
        for r in csv.DictReader(f):
            out[r['symbol']].add(r['date'])
    for s, d in OLD_BREAKS:
        out[s].add(d)
    return out


def columns(days):
    return {k: [x[i] for x in days] for i, k in enumerate(FIELDS)}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def years_of(days):
    """{year: [days in F&O, days with IV, average IV, average movement, average jodi %, biggest movement]}"""
    by = defaultdict(list)
    for x in days:
        by[x[0][:4]].append(x)
    return {y: [len(v), sum(x[4] is not None for x in v), mean([x[4] for x in v]), mean([x[2] for x in v]),
                mean([x[5] for x in v]), max((x[2] for x in v if x[2] is not None), default=None)] for y, v in by.items()}


def stints(days, old=()):
    """[[first day, last day], ...] in F&O"""
    out = [list(x) for x in old]
    for d in days:
        if out and (dt.date.fromisoformat(d) - dt.date.fromisoformat(out[-1][1])).days <= GAP:
            out[-1][1] = max(d, out[-1][1])
        else:
            out.append([d, d])
    return out


def safe(s):
    return re.sub(r'[^A-Z0-9_-]', '_', s)


# ---------------------------------------------------------------- packing

def full(store, raw, today):
    """every script file, the index and the Excel files from all years"""
    rows = [r for y in sorted(raw) for r in raw[y]]
    name = join_names(rows, renames())
    by, isin, tdays = defaultdict(list), {}, sorted({r['d'] for r in rows})
    for r in rows:
        by[name[r['s']]].append(r)
        if r['isin']:
            isin[r['isin']] = name[r['s']]
    index, data, ex = {}, {}, ex_dates()
    for s, rs in sorted(by.items()):
        rs.sort(key=lambda r: r['d'])
        days = data[s] = series(rs, tdays, ex.get(s, ()))
        store.put('history/s/%s.json.gz' % safe(s), packj(columns(days)))
        olds = list(dict.fromkeys(r['s'] for r in rs if r['s'] != s))
        index[s] = {'old': olds, 'in': stints([x[0] for x in days]), 'y': years_of(days), 'f': 1}
    idx = {'v': int(time.time()), 'base': tdays[-1], 'from': tdays[0], 'to': tdays[-1], 'days': len(tdays),
           'isin': isin, 's': index}
    for key, title, col in (('IV', 'ATM IV %', 4), ('JODI', 'ATM jodi (CE + PE) as % of the price', 5), ('MOVEMENT', 'Daily movement %', 2)):
        store.put('history/xl/FO_%s_SINCE_2008.xlsx' % key, excel(key, title, col, data, index, tdays))
    save(store, idx, {})
    from build_ivcycle import save as save_ivcycle
    save_ivcycle(store, by, index, ex)
    print('history: %d scripts, %s to %s, %d days' % (len(index), tdays[0], tdays[-1], len(tdays)))


def save(store, idx, now):
    store.put('history/now.json.gz', packj({'v': idx['v'], 's': now}))
    store.put('history/index.json.gz', packj(idx))


def update(store, raw, idx):
    """only the days after 'base'"""
    rows = [r for y in sorted(raw) for r in raw[y]]
    tdays = sorted({r['d'] for r in rows})
    by = defaultdict(list)
    for r in rows:                              # this and last year: enough for this year's averages
        s = idx['isin'].get(r['isin'])
        if not s:
            s = next((k for k, x in idx['s'].items() if k == r['s'] or r['s'] in x['old']), r['s'])
        by[s].append(r)
    now, ex = {}, ex_dates()
    for s, rs in by.items():
        days = series(rs, tdays, ex.get(s, ()))
        new = [x for x in days if x[0] > idx['base']]
        if not new:
            continue
        now[s] = columns(new)
        e = idx['s'].setdefault(s, {'old': [], 'in': [], 'y': {}, 'f': 0})
        ys = years_of(days)
        e['y'].update({y: v for y, v in ys.items() if y >= idx['base'][:4]})
        e['in'] = stints([x[0] for x in new], e['in'])
    idx.update(to=tdays[-1], days=idx['days'] + sum(d > idx['to'] for d in tdays), v=int(time.time()))
    save(store, idx, now)
    print('history: up to %s, %d scripts since %s' % (idx['to'], len(now), idx['base']))


def excel(key, title, col, data, index, tdays):
    """one row per script, one column per day (newest on the right), scripts in F&O today first"""
    import xlsxwriter
    f = io.BytesIO()
    wb = xlsxwriter.Workbook(f, {'constant_memory': True})
    hd = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1, 'align': 'center'})
    hdd = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1, 'align': 'center', 'num_format': 'dd-mm-yy'})
    day, num, avg = wb.add_format({'num_format': 'dd-mm-yyyy'}), wb.add_format({'num_format': '0.00'}), wb.add_format({'num_format': '0.00', 'bg_color': '#FFF2CC'})
    est = wb.add_format({'num_format': '0.00', 'italic': True, 'font_color': '#7F7F7F'})
    live = lambda s: index[s]['in'][-1][1] == tdays[-1]
    order = sorted(data, key=lambda s: (not live(s), s))
    d8 = lambda d: dt.datetime.strptime(d, '%Y-%m-%d')
    years = sorted({y for s in order for y in index[s]['y']})
    c = {4: 2, 2: 3, 5: 4}[col]
    ws = wb.add_worksheet('YEARLY')
    ws.set_column(0, 1, 15)
    ws.set_column(2, 4, 12)
    ws.set_column(5, 5, 14)
    ws.write_row(0, 0, ['Script', 'Old names', 'In F&O from', 'Till', 'Now', 'Days in F&O'] + ['Avg ' + y for y in years], hd)
    for i, s in enumerate(order, 1):
        x = index[s]
        ws.write_row(i, 0, [s, ', '.join(x['old'])])
        ws.write_datetime(i, 2, d8(x['in'][0][0]), day)
        ws.write_datetime(i, 3, d8(x['in'][-1][1]), day)
        ws.write_row(i, 4, ['In F&O' if live(s) else 'Left', sum(v[0] for v in x['y'].values())])
        for j, y in enumerate(years):
            if y in x['y'] and x['y'][y][c] is not None:
                ws.write_number(i, 6 + j, x['y'][y][c], avg)
    ws.freeze_panes(1, 1)
    ws.autofilter(0, 0, len(order), 5)
    ws = wb.add_worksheet(key)
    ws.set_column(0, 0, 15)
    ws.set_column(1, len(tdays), 7.5)
    ws.write_string(0, 0, 'Script', hd)
    pos = {d: i + 1 for i, d in enumerate(tdays)}
    for d, i in pos.items():
        ws.write_datetime(0, i, d8(d), hdd)
    for i, s in enumerate(order, 1):
        ws.write_string(i, 0, s)
        for x in data[s]:
            if x[col] is not None:
                ws.write_number(i, pos[x[0]], x[col], est if x[14] and col != 2 else num)
    ws.freeze_panes(1, 1)
    ws = wb.add_worksheet('Info')
    ws.set_column(0, 0, 130)
    for i, t in enumerate([
            'GSKK VolEdge - F&O history since 2008: ' + title,
            'Source: NSE daily share and F&O files (closing prices). Every stock that had futures and options that day, also those that left.',
            'IV: worked out from the closing ATM call + put and the future of the same month. It is not the live IV of the website, so it can differ a little.',
            'IV and jodi are of the current month; in the last 5 trading days before expiry they are of the next month.',
            'Jodi % = (ATM call + ATM put) / share price x 100. Movement % = max(High - Low, High - previous close, previous close - Low) / close x 100.',
            'Grey, slanted number = only the call or only the put traded that day; the other one is worked out from the future. Common before 2013.',
            'Empty cell = the script was not in F&O that day, or no option near the price was traded.']):
        ws.write_string(i, 0, t)
    wb.close()
    return f.getvalue()


def main():
    today = dt.datetime.now(IST).date()
    if len(sys.argv) > 1:
        store = Folder(sys.argv[1])
    else:
        from paper_calls import storage
        b = storage()
        if not b:
            print('history: no Supabase secrets, skipped')
            return
        store = Bucket(b)
    blob = store.get('history/index.json.gz')
    idx = json.loads(gzip.decompress(blob)) if blob else None
    all_years = not idx or bool(os.environ.get('FULL')) or idx['base'][:7] < today.isoformat()[:7]
    store.get_done = lambda y: not all_years and y < today.year - 1
    raw = update_raw(store, today)
    if not any(raw.values()):
        raise SystemExit('history: no data')
    if all_years:
        full(store, raw, today)
    elif max(r[-1]['d'] for r in raw.values() if r) > idx['to']:
        update(store, raw, idx)
    else:
        print('history: nothing new since', idx['to'])


if __name__ == '__main__':
    main()
