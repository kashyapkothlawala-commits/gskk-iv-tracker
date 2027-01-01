"""Build the data behind the Movement, Results and Scanner pages.

Inputs : docs/data/sym/*.json (IV history, plus spot 'px' / straddle 'st' from live runs)
         docs/data/px/*.json  (daily OHLC from Angel One)
         data/result_history.csv (Excel, 2016+), data/results_online.csv (NSE)
         data/result_times.csv, data/results_live.csv (time of the result filing, for the gap scanner)
Outputs: docs/data/movement.json, docs/data/move_days.json, docs/data/results.json, docs/data/res/<S>.json, docs/data/gaps.json,
         docs/data/result_iv.json (Result IV dashboard: IV from the announce day to 5 days after the result),
         docs/data/scanner.json, docs/data/sectors.json, docs/data/sec/<SECTOR>.json,
         data/sector_moves.csv (sector-wise daily average movement, full history, opens in Excel)
All numbers are historical statistics. They are not predictions or advice.
"""
import bisect
import csv
import datetime as dt
import glob
import json
import math
import os
import re
import statistics as st
from collections import defaultdict

import announced

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
LIVE_START = '2026-12-21'   # hourly readings exist only from the live collector
SLOTS = ['09:30', '10:30', '11:30', '12:00', '12:30', '13:30', '14:30', '15:25']
WIN = 5                 # days before / after a result
TUESDAY_FROM = dt.date(2025, 9, 1)   # NSE monthly expiry moved from Thursday to Tuesday


def safe(sym):
    return re.sub(r'[^A-Z0-9_-]', '_', sym)


def r2(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, 2)


def load_json_or(path, default):
    return load_json(path) if os.path.exists(path) else default


def load_json(path):
    with open(path) as f:
        return json.load(f)


def dump(name, obj):
    """write a data file; a file whose content did not change is left alone, so it is not uploaded
    again (this runs after every IV slot, and most result / sector files stay the same)"""
    path = os.path.join(DATA, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(obj, separators=(',', ':'))
    try:
        with open(path) as f:
            if f.read() == text:
                return
    except OSError:
        pass
    with open(path, 'w') as f:
        f.write(text)


def true_range(h, l, c, prev):
    """True Range % = max(High - Low, High - prev Close, prev Close - Low) / Close x 100.
    Counts the overnight gap. Falls back to (High - Low) / Close without a usable previous close
    (first day, or a 30 %+ jump = split / bonus)."""
    if not (h and l and c):
        return None
    if prev and abs(c / prev - 1) < 0.30:
        return max(h - l, h - prev, prev - l) / c * 100
    return (h - l) / c * 100


SPLIT_RATIOS = (1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100)


def split_factor(prev, op):
    """how many new shares one old share became, from the last close before and the first price after:
    20 for BOSCHLTD on 23-12-2026 (1:5 split and 3:1 bonus). 1 = no split / bonus. Only a fall of 30 % or more
    that is close to a usual ratio counts, so a real crash or a demerger normally stays as it is."""
    if not prev or not op or prev / op < 1 / 0.7:
        return 1
    f = min(SPLIT_RATIOS, key=lambda x: abs(math.log(prev / op / x)))
    return f if abs(math.log(prev / op / f)) < 0.09 else 1


def rescale(row, f):
    """a daily candle [date, o, h, l, c, volume] in new shares"""
    return [row[0]] + [round(x / f, 2) if x else x for x in row[1:5]] + [int(v * f) if v else v for v in row[5:]]


def split_adjust(rows):
    """candles before a split / bonus in new shares, so the day has no false fall"""
    out, f = [], 1
    for i in range(len(rows) - 1, -1, -1):
        out.append(rescale(rows[i], f) if f != 1 else rows[i])
        if i:
            f *= split_factor(rows[i - 1][4], rows[i][1])
    return out[::-1]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


# ---------------------------------------------------------------- calendars

def monthly_expiry(year, month, trading_days):
    """last Thursday (before Sep 2025) / last Tuesday of the month, moved back over holidays"""
    last = dt.date(year, month, 28)
    while (last + dt.timedelta(days=1)).month == month:
        last += dt.timedelta(days=1)
    wd = 1 if dt.date(year, month, 1) >= TUESDAY_FROM else 3
    d = last
    while d.weekday() != wd:
        d -= dt.timedelta(days=1)
    if trading_days and trading_days[0] <= d <= trading_days[-1]:
        while d not in trading_days and d > trading_days[0]:
            d -= dt.timedelta(days=1)
    return d


def next_expiry(day, trading_days):
    e = monthly_expiry(day.year, day.month, trading_days)
    if e < day:
        y, m = (day.year + (day.month == 12), day.month % 12 + 1)
        e = monthly_expiry(y, m, trading_days)
    return e


# ---------------------------------------------------------------- loaders

FO_EXTRA = ('INDIAVIX', 'SENSEX', 'BANKEX')   # followed too, but not in NSE's F&O list


def fo_now():
    """scripts in F&O now (data/fo_names.csv, kept up to date from NSE's list by fetch_news.py), or None when that
    list cannot be read or is clearly not complete: then nothing is left out"""
    path = os.path.join(ROOT, 'data', 'fo_names.csv')
    if not os.path.exists(path):
        return None
    with open(path) as f:
        syms = {(r.get('symbol') or '').strip().upper() for r in csv.DictReader(f)} - {''}
    return syms | set(FO_EXTRA) if len(syms) >= 100 else None


def in_fo(old=False):
    """test for a symbol: is it used in the daily pages? A script that left F&O is historical data: its files in sym/
    and px/ stay as they are and only the sheets (and the backtests, old=True) read them. Back in F&O = used again."""
    fo = None if old else fo_now()
    return lambda s: fo is None or s in fo


def load_iv(old=False):
    """symbol -> {'daily': {date: close IV}, 'am': {date: 9:30 IV}, 'slots': {slot: [(date, iv)]}, raw}"""
    out, use = {}, in_fo(old)
    for p in glob.glob(os.path.join(DATA, 'sym', '*.json')):
        d = load_json(p)
        if not use(d['symbol']):
            continue
        daily, am, slots = {}, {}, defaultdict(dict)
        for ts, v in d.get('iv', []):
            day, sl = ts[:10], ts[11:]
            daily[day] = v           # sorted, so the last reading of the day wins
            if sl == '09:30':
                am[day] = v
            slots[sl][day] = v
        out[d['symbol']] = {'daily': daily, 'am': am, 'slots': slots, 'raw': d}
    return out


def load_px(old=False):
    out, use = {}, in_fo(old)
    for p in glob.glob(os.path.join(DATA, 'px', '*.json')):
        d = load_json(p)
        if not use(d['symbol']):
            continue
        rows = [r for r in d['d'] if r[4]]
        if rows:
            out[d['symbol']] = rows
    return out


def load_results(today):
    """symbol -> sorted list of (date, note). NSE dates win over Excel dates within 20 days."""
    ev = defaultdict(dict)
    def add(sym, d, note, prio):
        for k in list(ev[sym]):
            if abs((k - d).days) < 20:
                if ev[sym][k][1] >= prio:
                    return
                del ev[sym][k]
        ev[sym][d] = (note, prio)
    # NSE first: when NSE and BSE both have the date (same prio), the NSE one is kept
    for name, prio in (('result_history.csv', 1), ('results_online.csv', 2), ('results_bse.csv', 2), ('results_live.csv', 2),
                       ('results_upcoming.csv', 2)):
        path = os.path.join(ROOT, 'data', name)
        if not os.path.exists(path):
            continue
        with open(path) as f:
            for r in csv.DictReader(f):
                try:
                    d = dt.date.fromisoformat(r['date'])
                except ValueError:
                    continue
                add(r['symbol'].strip().upper(), d, (r.get('note') or r.get('purpose') or '').strip(), prio)
    # manual next result dates typed by the user (data/results.csv) count as upcoming
    path = os.path.join(ROOT, 'data', 'results.csv')
    if os.path.exists(path):
        with open(path) as f:
            for r in csv.DictReader(f):
                try:
                    d = dt.date.fromisoformat(r['result_date'])
                except ValueError:
                    continue
                if d >= today:
                    add(r['symbol'].strip().upper(), d, 'manual', 3)
    return {s: sorted((d, n[0]) for d, n in v.items()) for s, v in ev.items()}


# ---------------------------------------------------------------- movement

MOVE_DAYS = 500    # daily ranges kept per script for the days choice on the Movement page


def movement(px, today):
    rows, days = [], {}
    for s, d in px.items():
        start = (today - dt.timedelta(days=183)).isoformat()
        k0 = next((i for i, r in enumerate(d) if r[0] >= start), len(d))
        six = d[k0:]
        if len(six) < 5:
            continue
        rng = [true_range(r[2], r[3], r[4], d[k0 + i - 1][4] if k0 + i else None) for i, r in enumerate(six)]
        chg = [None] + [(six[i][4] / six[i - 1][4] - 1) * 100 for i in range(1, len(six))]
        rows.append({
            's': s, 'c': six[-1][4], 'd': six[-1][0],
            'chg': r2(chg[-1]), 'rng': r2(rng[-1]),
            'r5': r2(mean(rng[-5:])), 'r20': r2(mean(rng[-20:])), 'r6m': r2(mean(rng)),
            'rmax': r2(max(rng)), 'ac6m': r2(mean([abs(x) for x in chg if x is not None])),
            'hi': max(r[2] for r in six), 'lo': min(r[3] for r in six),
        })
        k1 = max(0, len(d) - MOVE_DAYS)
        days[s] = [r2(true_range(r[2], r[3], r[4], d[i - 1][4] if i else None)) for i, r in enumerate(d[k1:], k1)]
    dump('movement.json', {'rows': rows})
    dump('move_days.json', {'max': MOVE_DAYS, 'r': days})   # oldest first; fetched only when a viewer picks days


# ---------------------------------------------------------------- sector-wise average movement

SEC_DAYS = 250          # trading days shown in the date-wise grid and member tables (~1 year)
SPLIT_CHG = 30          # a close-to-close move this big is almost always a split/bonus: ignore that day's Chg


def load_sectors():
    """symbol -> sector. data/sectors.csv (from the Excel) wins; data/sectors_extra.csv fills the rest."""
    out = {}
    for name in ('sectors_extra.csv', 'sectors.csv'):
        path = os.path.join(ROOT, 'data', name)
        if os.path.exists(path):
            with open(path) as f:
                for r in csv.DictReader(f):
                    sym, sec = (r.get('symbol') or '').strip().upper(), (r.get('sector') or '').strip().upper()
                    if sym and sec:
                        out[sym] = sec
    return out


def sec_file(sec):
    return re.sub(r'[^A-Z0-9_-]', '_', sec)


def sector_moves(px, today):
    """Average daily movement of every sector, date by date.

    Per script per day: Range % = True Range % (max(High-Low, High-prev Close, prev Close-Low)/Close*100),
    Chg % = Close/prev Close-1.
    Per sector per day: plain average over the scripts that traded that day.
    'ALL' = all F&O stocks (indices left out). Sector = today's sector list applied to the past.
    """
    secmap = load_sectors()
    per = defaultdict(lambda: defaultdict(list))   # sector -> date -> [(sym, rng, chg)]
    members = defaultdict(set)
    for s, rows in px.items():
        if s == 'INDIAVIX':
            continue
        sec = secmap.get(s, 'OTHER')
        groups = [sec] + ([] if sec == 'INDX' else ['ALL'])
        for g in groups:
            members[g].add(s)
        for i, r in enumerate(rows):
            if not (r[2] and r[3] and r[4]):
                continue
            rng = true_range(r[2], r[3], r[4], rows[i - 1][4] if i else None)
            chg = (r[4] / rows[i - 1][4] - 1) * 100 if i and rows[i - 1][4] else None
            if chg is not None and abs(chg) >= SPLIT_CHG:
                chg = None
            for g in groups:
                per[g][r[0]].append((s, rng, chg))

    def agg(lst):
        ch = [x[2] for x in lst if x[2] is not None]
        return [len(lst), r2(mean([x[1] for x in lst])), r2(mean([abs(c) for c in ch])), r2(mean(ch)),
                sum(c > 0 for c in ch), sum(c < 0 for c in ch)]

    alldays = sorted({d for g in per.values() for d in g})
    days = alldays[-SEC_DAYS:]
    order = sorted(per, key=lambda g: (g != 'ALL', g == 'INDX', g == 'OTHER', g))
    summary, grid, csv_rows = [], {}, []
    six = (today - dt.timedelta(days=183)).isoformat()
    for g in order:
        hist = [[d] + agg(per[g][d]) for d in sorted(per[g])]   # [date, n, rng, |chg|, chg, up, down]
        for h in hist:
            csv_rows.append([h[0], g] + h[1:])
        rng = [h[2] for h in hist]
        last = hist[-1]
        summary.append({'k': g, 'n': len(members[g]), 'd': last[0], 'cnt': last[1], 'rng': last[2], 'ac': last[3],
                        'chg': last[4], 'up': last[5], 'dn': last[6],
                        'r5': r2(mean(rng[-5:])), 'r20': r2(mean(rng[-20:])),
                        'r6m': r2(mean([h[2] for h in hist if h[0] >= six])),
                        'a20': r2(mean([h[3] for h in hist[-20:]])),
                        'from': hist[0][0]})
        by = {h[0]: h[1:] for h in hist}
        grid[g] = [by.get(d) for d in days]
        dump('sec/%s.json' % sec_file(g), {
            'k': g, 'members': sorted(members[g]), 'd': hist,
            'm': {d: [[x[0], r2(x[1]), r2(x[2])] for x in per[g][d]] for d in days if d in per[g]} if g != 'ALL' else {}})
    dump('sectors.json', {'upd': dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M'), 'days': days,
                          'rows': summary, 'v': grid})
    # permanent, Excel-friendly copy kept in the repo (data/ is committed by the daily run)
    csv_rows.sort(key=lambda r: (r[0], order.index(r[1])))
    with open(os.path.join(ROOT, 'data', 'sector_moves.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'sector', 'scripts', 'avg_range_pct', 'avg_abs_chg_pct', 'avg_chg_pct', 'up', 'down'])
        w.writerows(csv_rows)


# ---------------------------------------------------------------- results

def iv_on(daily_iv, days, i):
    if 0 <= i < len(days):
        return daily_iv.get(days[i].isoformat())
    return None


def result_events(sym, results, px, iv, tdays):
    """per past result: IV and % price change from d-5 to d+5 (trading days)"""
    rows = px.get(sym) or []
    close = {dt.date.fromisoformat(r[0]): r for r in rows}
    daily_iv = (iv.get(sym) or {}).get('daily', {})
    events = []
    for d, note in results:
        i = bisect.bisect_left(tdays, d)
        if i >= len(tdays) or i < WIN + 1:
            continue
        base_row = close.get(tdays[i - 1])
        ivs = [iv_on(daily_iv, tdays, i + k) for k in range(-WIN, WIN + 1)]
        pcts, hl = [], []
        for k in range(-WIN, WIN + 1):
            r = close.get(tdays[i + k]) if 0 <= i + k < len(tdays) else None
            pcts.append(r2((r[4] / base_row[4] - 1) * 100) if (r and base_row) else None)
            pr = close.get(tdays[i + k - 1]) if 0 <= i + k - 1 < len(tdays) else None
            hl.append(r2(true_range(r[2], r[3], r[4], pr[4] if pr else None)) if r else None)
        if not base_row and not any(ivs):
            continue
        # move of the reaction day (results are often after market -> next day)
        day_moves = []
        for k in (0, 1):
            a, b = close.get(tdays[i + k - 1]) if i + k - 1 >= 0 else None, close.get(tdays[i + k]) if i + k < len(tdays) else None
            if a and b:
                day_moves.append((b[4] / a[4] - 1) * 100)
        react = max(day_moves, key=abs) if day_moves else None
        pre, post = ivs[WIN - 1], ivs[WIN + 2] if len(ivs) > WIN + 2 else None
        events.append({
            'd': d.isoformat(), 'n': note, 'iv': ivs, 'p': pcts, 'hl': hl,
            'mv': r2(react), 'crush': r2(post - pre) if (pre and post) else None,
            'ramp': r2(ivs[WIN - 1] - ivs[0]) if (ivs[0] and ivs[WIN - 1]) else None,
        })
    return events


def result_dates(name, col='date'):
    out = defaultdict(set)
    path = os.path.join(ROOT, 'data', name)
    if os.path.exists(path):
        with open(path) as f:
            for r in csv.DictReader(f):
                try:
                    out[r['symbol'].strip().upper()].add(dt.date.fromisoformat(r[col]))
                except ValueError:
                    pass
    return out


def near(dates, d, days=20):
    x = min(dates, key=lambda x: abs((x - d).days), default=None)
    return x if x is not None and abs((x - d).days) < days else None


def check(nse, bse, manual):
    """verification of one result date: both / diff / nse / bse / manual"""
    if nse and bse:
        return 'both' if nse == bse else 'diff'
    return 'nse' if nse else 'bse' if bse else 'manual' if manual else ''


def results_pages(results, px, iv, tdays, today, gsum=None):
    gsum = gsum or {}
    upcoming, old_rows, summary = [], [], {}
    ex, on, bs = result_dates('result_history.csv'), result_dates('results_online.csv'), result_dates('results_bse.csv')
    # dates seen by the live watch since the last daily run
    for have, col in ((on, 'nse'), (bs, 'bse')):
        for s, v in result_dates('results_upcoming.csv', col).items():
            have[s] |= v
    for sym, evs in results.items():
        past = [(d, n) for d, n in evs if d < today]
        fut = [(d, n) for d, n in evs if d >= today]
        events = result_events(sym, past, px, iv, tdays)
        if events:
            dump('res/%s.json' % safe(sym), {'symbol': sym, 'ev': events})
        last8 = events[-8:]
        sm = {
            'ne': len(events),
            'mv': r2(mean([abs(e['mv']) for e in last8 if e['mv'] is not None])),
            'up': sum(1 for e in last8 if (e['mv'] or 0) > 0), 'cnt': sum(1 for e in last8 if e['mv'] is not None),
            'crush': r2(mean([e['crush'] for e in last8])), 'ramp': r2(mean([e['ramp'] for e in last8])),
        }
        summary[sym] = sm
        for d, n in past:
            old_rows.append([sym, d.isoformat(), n])
        if fut:
            d, n = fut[0]
            nd, bd = near(on.get(sym, ()), d), near(bs.get(sym, ()), d)
            upcoming.append({'s': sym, 'd': d.isoformat(), 'days': (d - today).days, 'exp': False, 'n': n, **sm, **gsum.get(sym, {}),
                             'nse': nd and nd.isoformat(), 'bse': bd and bd.isoformat(), 'chk': check(nd, bd, n == 'manual'),
                             'prev': [p[0].isoformat() for p in past[-4:]]})
        elif past:
            # expected: same quarter one year ago + 1 year, if still ahead
            cand = [d for d, _ in past if dt.date(d.year + 1, d.month, min(d.day, 28)) >= today]
            if cand:
                ly = cand[0]
                d = dt.date(ly.year + 1, ly.month, min(ly.day, 28))
                upcoming.append({'s': sym, 'd': d.isoformat(), 'days': (d - today).days, 'exp': True, 'n': 'expected (last year %s)' % ly.isoformat(),
                                 'nse': None, 'bse': None, 'chk': 'exp', **sm, **gsum.get(sym, {}), 'prev': [p[0].isoformat() for p in past[-4:]]})
    # verify Excel dates against NSE: 'ok' same day, '+3'/-2 days apart, 'nse-' not found on NSE, 'nse' from NSE only
    on_start = min((min(v) for v in on.values()), default=today)
    for r in old_rows:
        sym, d = r[0], dt.date.fromisoformat(r[1])
        e = min(ex.get(sym, ()), key=lambda x: abs((x - d).days), default=None)
        o = min(on.get(sym, ()), key=lambda x: abs((x - d).days), default=None)
        e_near = e is not None and abs((e - d).days) < 20
        o_near = o is not None and abs((o - d).days) < 20
        if e_near and o_near:
            k = (o - e).days
            r.append('ok' if k == 0 else '%+d' % k)
            r.append(e.isoformat())
        elif e_near:
            r.append('nse-' if d >= on_start else 'old')
            r.append(e.isoformat())
        else:
            r.append('nse' if o_near else 'bse')
            r.append('')
        b = near(bs.get(sym, ()), d)
        r.append(b.isoformat() if b else '')      # BSE date, to cross-check
    upcoming.sort(key=lambda r: r['d'])
    old_rows.sort(key=lambda r: (r[1], r[0]), reverse=True)
    dump('results.json', {'today': today.isoformat(), 'upcoming': upcoming, 'old': old_rows})
    return summary


# ---------------------------------------------------------------- result IV dashboard

RIV_BACK = 400          # past results shown (calendar days)
RIV_AHEAD = 60          # upcoming results shown (calendar days)
RIV_HOURLY = 75         # results this recent (or upcoming) carry every IV slot of every day
RIV_EST = 15            # announce day not known: start this many trading days before the result
RIV_MAX = 40            # never more than this many trading days before the result


def load_bhav(years):
    """(symbol, day) -> NSE closing-file line (history_days.py: e1/iv1/ce1/pe1 near month, e2/iv2/ce2/pe2 next month)
    for these years. From HISTORY_DIR (<year>.csv.gz) when set, else the private 'owner' bucket (history_raw/).
    Empty when neither is there, so the site still builds."""
    out = {}
    blobs = []
    local = os.environ.get('HISTORY_DIR')
    try:
        if local:
            for y in years:
                path = os.path.join(local, '%d.csv.gz' % y)
                if os.path.exists(path):
                    blobs.append(open(path, 'rb').read())
        elif os.environ.get('SUPABASE_URL') and os.environ.get('SUPABASE_SECRET_KEY'):
            from supabase import create_client
            b = create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SECRET_KEY']).storage.from_('owner')
            have = {f['name'] for f in b.list('history_raw', {'limit': 1000})}
            for y in years:
                if '%d.csv.gz' % y in have:
                    blobs.append(b.download('history_raw/%d.csv.gz' % y))
        import gzip, io  # noqa: E401
        for blob in blobs:
            for r in csv.DictReader(io.StringIO(gzip.decompress(blob).decode())):
                out[(r['s'], r['d'])] = r
    except Exception as e:  # noqa: BLE001  the dashboard still builds from the site's own IV
        print('NSE closing-file history not read:', type(e).__name__, e)
    print('NSE closing-file history: %d files, %d lines for years %s' % (len(blobs), len(out), list(years)))
    return out


def bhav_pick(r, month):
    """IV and jodi % of the expiry in this month (YYYY-MM) from one closing-file line: (iv, jodi) or (None, None)"""
    if not r:
        return None, None
    for n in ('1', '2'):
        if (r.get('e' + n) or '')[:7] == month and r.get('iv' + n):
            iv = float(r['iv' + n])
            try:
                jo = (float(r['ce' + n]) + float(r['pe' + n])) / float(r['c']) * 100
            except (TypeError, ValueError, ZeroDivisionError):
                jo = None
            return iv, jo
    return None, None


def result_iv(results, px, iv, tdays, today):
    """docs/data/result_iv.json: one row per result, IV of every trading day from the day the result date
    was announced (data/result_announced.csv) to D+5, the result day marked. The IV keeps filling in
    by itself, since this runs after every IV slot.

    IV and JODI are always of the result's own expiry month: the first monthly expiry after D+1 (a result on
    or after that month's expiry, or the day before it, belongs to the next one). The saved main series is the nearest expiry, so on
    days when that is an earlier month the next-month series ('nx' IV, 'stx' straddle, saved only in the
    last 15 days before an expiry) is used, and where that does not exist the day is left empty rather
    than showing the wrong month's IV."""
    ann = announced.load()
    # JODI (straddle % of price) and MOVEMENT (true range %) per day, the same numbers as the JODI / Movement sheets
    from build_grids import series_jodi  # noqa: E402  (build_grids imports this module)
    raws = [v['raw'] for v in iv.values()]
    jodi = series_jodi(load_json_or(os.path.join(DATA, 'old', 'jodi.json'), {}), raws)
    jodi_nx = series_jodi({}, raws, 'stx')
    old_move = load_json_or(os.path.join(DATA, 'old', 'move.json'), {})
    by_sym = defaultdict(list)
    for s2, rd in ann:
        by_sym[s2].append(rd)
    lo, hi = today - dt.timedelta(days=RIV_BACK), today + dt.timedelta(days=RIV_AHEAD)
    hcut = today - dt.timedelta(days=RIV_HOURLY)
    exp_cache = {}
    bh = load_bhav(sorted({lo.year, today.year}))
    cmp_ = []          # site IV vs closing-file IV on days both have the result month, to see that they match

    def exp_after(d):
        """first monthly expiry strictly after day d (the series the collector saves as main on day d)"""
        k = d + dt.timedelta(days=1)
        if k not in exp_cache:
            exp_cache[k] = next_expiry(k, tdays)
        return exp_cache[k]

    stat = defaultdict(int)
    rows = []
    for sym, evs in results.items():
        siv = iv.get(sym) or {}
        daily, am, slots = siv.get('daily', {}), siv.get('am', {}), siv.get('slots', {})
        nxd, nxam, nxsl = {}, {}, defaultdict(dict)
        for ts, v in (siv.get('raw') or {}).get('nx', []):
            nxd[ts[:10]] = v
            if ts[11:16] == '09:30':
                nxam[ts[:10]] = v
            nxsl[ts[11:16]][ts[:10]] = v
        prow = px.get(sym) or []
        close = {r[0]: r[4] for r in prow}
        move = dict(old_move.get(sym) or {})
        for k in range(1, len(prow)):
            tr = true_range(prow[k][2], prow[k][3], prow[k][4], prow[k - 1][4])
            if tr is not None:
                move[prow[k][0]] = round(tr, 2)
        jd, jdx = jodi.get(sym) or {}, jodi_nx.get(sym) or {}
        known = by_sym.get(sym, [])
        for rdate, note in evs:
            if not lo <= rdate <= hi:
                continue
            i = bisect.bisect_left(tdays, rdate)          # D0: the result day, or the next trading day
            if i >= len(tdays) or rdate < tdays[0]:
                continue
            # announce day of this result (the same meeting can sit a few days off between NSE / BSE / Excel)
            a, src = None, 'est'
            near_rd = [k for k in known if abs((dt.date.fromisoformat(k) - rdate).days) <= 7]
            if near_rd:
                k = min(near_rd, key=lambda k: abs((dt.date.fromisoformat(k) - rdate).days))
                a, src = dt.date.fromisoformat(ann[(sym, k)][0]), ann[(sym, k)][1]
            if a is not None and a <= rdate:
                j = bisect.bisect_left(tdays, a)
            else:
                a, src, j = None, 'est', i - RIV_EST
            j = max(j, i - RIV_MAX, 0)
            days = tdays[j:i + WIN + 1]
            ds = [d.isoformat() for d in days]
            # the result's own expiry month; a result whose month expires by D+1 (no reaction day left in it)
            # belongs to the next month
            target = exp_after(tdays[i + 1] if i + 1 < len(tdays) else tdays[i])
            # per day: which saved series is that month: 'm' main, 'n' next month, '' none (other month only)
            ser = []
            for d in days:
                if d >= target:
                    ser.append('')                        # that expiry is over
                elif exp_after(d) == target:
                    ser.append('m')
                elif exp_after(exp_after(d)) == target:
                    ser.append('n')
                else:
                    ser.append('')
            pick = lambda m, n, d, w: (m.get(d) if w == 'm' else n.get(d) if w == 'n' else None)
            tm = target.isoformat()[:7]
            ivs, jos, srcs = [], [], ''
            for d, w in zip(ds, ser):
                v, jv = pick(daily, nxd, d, w), pick(jd, jdx, d, w)
                b_iv, b_jo = bhav_pick(bh.get((sym, d)), tm) if d < target.isoformat() else (None, None)
                if v is not None and b_iv:
                    cmp_.append((v, b_iv))
                sc = 's' if v is not None else ''
                if v is None and b_iv:
                    v, sc = b_iv, 'b'
                if jv is None and b_jo:
                    jv = b_jo
                ivs.append(r2(v)); jos.append(r2(jv)); srcs += sc or '-'
            if not any(ivs) and rdate < today:
                continue
            for d, w, v, sc_ in zip(ds, ser, ivs, srcs):
                if d > today.isoformat():
                    continue
                stat['days'] += 1
                if v is not None:
                    stat['ok_' + (w if sc_ != 'b' else 'b')] += 1
                elif w == '' and daily.get(d) is not None:
                    stat['other_month'] += 1           # only another month's IV is saved for this day
                elif w == 'n':
                    stat['no_next'] += 1               # next month not saved (more than 15 days before expiry)
            row = {'s': sym, 'rd': rdate.isoformat(), 'd0': i - j, 'an': a.isoformat() if a else None, 'src': src,
                   'n': (note or '')[:60], 'days': ds, 'ex': target.isoformat(), 'ser': ''.join(w or '-' for w in ser), 'iv_src': srcs,
                   'iv': ivs, 'am': [r2(pick(am, nxam, d, w)) for d, w in zip(ds, ser)],
                   'c': [r2(close.get(d)) for d in ds],
                   'mv': [r2(move.get(d)) for d in ds], 'jo': jos}
            if rdate >= hcut:
                row['h'] = [[r2(pick(slots.get(sl, {}), nxsl.get(sl, {}), d, w)) for sl in SLOTS] for d, w in zip(ds, ser)]
            rows.append(row)
    rows.sort(key=lambda r: (r['rd'], r['s']))
    print('result IV month check: %d past days; result month IV %d (site main %d, site next-month %d, NSE closing file %d); '
          'left empty: %d with only an earlier month saved, %d next month not saved'
          % (stat['days'], stat['ok_m'] + stat['ok_n'] + stat['ok_b'], stat['ok_m'], stat['ok_n'], stat['ok_b'],
             stat['other_month'], stat['no_next']))
    if cmp_:
        dif = sorted(abs(a - b) for a, b in cmp_)
        rat = sorted(a / b for a, b in cmp_ if b)
        print('site IV vs NSE closing-file IV on %d days: median gap %.2f IV points, 90%% within %.2f, median ratio %.3f'
              % (len(dif), dif[len(dif) // 2], dif[int(len(dif) * .9)], rat[len(rat) // 2]))
    dump('result_iv.json', {'today': today.isoformat(), 'upd': dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M'),
                            'slots': SLOTS, 'win': WIN, 'rows': rows})
    dump('bep.json', {'today': today.isoformat(), 'cols': BEP_COLS, 'rows': bep_rows(rows, today)})
    return len(rows)


# ---------------------------------------------------------------- B.E.P. IV (IV Cycle on ganndates.html)

BEP_COLS = ['s', 'rd', 'an', 'ex', 'a', 'iva', 'joa', 'bep', 'n', 'ivn', 'need', 'jon']


def bep_iv(iv, ex, a, b):
    """the IV that keeps the ATM premium of day a unchanged on day b: premium is about IV x root of the days to expiry"""
    left = (ex - b).days
    return iv * math.sqrt((ex - a).days / left) if left > 0 else None


def bep_rows(rows, today):
    """rows of result_iv() whose announce day is known -> BEP_COLS. IVs are of the result's own expiry month (ex).
    a, iva, joa = the announce day (or the first day after it with an IV of that month), its IV and its jodi %
    bep         = B.E.P. IV on the result date (a holiday: the last trading day before it)
    n, ivn, jon = the last close before the result date, its IV and jodi %; for a coming result: the last day with an IV
    need        = B.E.P. IV on day n: ivn above it = the premium has grown since a"""
    iso, out = dt.date.fromisoformat, []
    for r in rows:
        if not r['an']:
            continue
        ex, now = iso(r['ex']), today.isoformat()
        have = [k for k, d in enumerate(r['days']) if d < r['rd'] and d <= now and r['iv'][k]]
        held = [d for d in r['days'] if d <= r['rd']]
        if not have or not held or held[-1] <= r['days'][have[0]]:
            continue
        a, n = have[0], have[-1]
        if r['rd'] < now and r['days'][n] != [d for d in held if d < r['rd']][-1]:
            continue                                      # no IV just before a past result: nothing to compare
        da, dn = iso(r['days'][a]), iso(r['days'][n])
        b = bep_iv(r['iv'][a], ex, da, iso(held[-1]))
        if b is None:
            continue
        out.append([r['s'], r['rd'], r['an'], r['ex'], r['days'][a], r['iv'][a], r['jo'][a], round(b, 1),
                    r['days'][n], r['iv'][n], round(bep_iv(r['iv'][a], ex, da, dn), 1), r['jo'][n]])
    return out


# ---------------------------------------------------------------- gap scanner (results outside market hours)

GAP_COLS = ['s', 'd', 't', 'k', 'b', 'r', 'bc', 'gap', 'hi', 'lo', 'cl', 'oc', 'pre', 'd3', 'ivb', 'ivo', 'ivr', 'em']
OPEN, CLOSE = '09:15', '15:30'


def load_times():
    """symbol -> sorted [datetime] of result filings (earliest filing of each result)"""
    out = defaultdict(set)
    for name, col in (('result_times.csv', 'time'), ('results_live.csv', 'time')):
        path = os.path.join(ROOT, 'data', name)
        if not os.path.exists(path):
            continue
        with open(path) as f:
            for r in csv.DictReader(f):
                try:
                    out[r['symbol'].strip().upper()].add(dt.datetime.strptime((r.get(col) or '')[:16], '%Y-%m-%d %H:%M'))
                except ValueError:
                    pass
    return {s: sorted(v) for s, v in out.items()}


def gap_events(sym, results, rows, daily_iv, am_iv, times, tdset, first, today):
    """one row per past result: where the result fell (after close / before open / holiday / in market / unknown)
    and the next session's open, high, low and close against the last close before the result"""
    bar = {r[0]: r for r in rows}
    days = [r[0] for r in rows]
    out = []
    for d, _ in results:
        if d >= today:
            continue
        # time of the first filing of this result (a day before to 3 days after the board meeting date)
        cand = [t for t in times if -1 <= (t.date() - d).days <= 3]
        t = min(cand) if cand else None
        day = t.date() if t else d
        ds = day.isoformat()
        trading = day in tdset if day >= first else day.weekday() < 5
        if t:
            hm = t.strftime('%H:%M')
            if trading and hm < OPEN:
                kind = 'bmo'
            elif trading and hm < CLOSE:
                kind = 'mkt'
            else:
                kind = 'amc' if trading else 'hol'
        else:
            kind = 'unk' if trading else 'hol'     # unknown time: assumed after market on the result day
        if kind in ('bmo', 'mkt'):
            j = bisect.bisect_left(days, ds)          # reaction = the result day itself
        else:
            j = bisect.bisect_right(days, ds)         # reaction = the next session
        if j < 6 or j >= len(days):
            continue
        b, r = bar[days[j - 1]], bar[days[j]]
        if (dt.date.fromisoformat(r[0]) - dt.date.fromisoformat(b[0])).days > 7 or not b[4] or not r[1]:
            continue                                  # a hole in the price data
        bc = b[4]
        pct = lambda x: r2((x / bc - 1) * 100) if x else None
        p5 = bar[days[j - 6]][4]
        d3 = bar[days[j + 2]][4] if j + 2 < len(days) else None
        ivb, ivr = daily_iv.get(b[0]), daily_iv.get(r[0])
        out.append([sym, d.isoformat(), t.strftime('%Y-%m-%d %H:%M') if t else '', kind, b[0], r[0], bc,
                    pct(r[1]), pct(r[2]), pct(r[3]), pct(r[4]), r2((r[4] / r[1] - 1) * 100),
                    r2((bc / p5 - 1) * 100) if p5 else None, pct(d3), r2(ivb), r2(am_iv.get(r[0])), r2(ivr),
                    r2(ivb / math.sqrt(252)) if ivb else None])
    return out


def gap_scanner(results, px, iv, tdays, today):
    times = load_times()
    tdset = {d for d in tdays if d <= today}
    first = min(tdset, default=today)
    ev = []
    for sym, evs in results.items():
        rows = px.get(sym)
        if not rows:
            continue
        v = iv.get(sym) or {}
        ev += gap_events(sym, evs, rows, v.get('daily', {}), v.get('am', {}), times.get(sym, []), tdset, first, today)
    ev.sort(key=lambda e: (e[1], e[0]), reverse=True)
    dump('gaps.json', {'today': today.isoformat(), 'cols': GAP_COLS, 'ev': ev,
                       'timed': sum(1 for e in ev if e[2])})
    # per script, for the Upcoming list: results with a known time outside market hours, last 5 years
    since = (today - dt.timedelta(days=5 * 365)).isoformat()
    by = defaultdict(list)
    for e in ev:
        if e[3] in ('amc', 'bmo', 'hol') and e[1] >= since and e[7] is not None:
            by[e[0]].append(e)
    summ = {}
    for sym, lst in by.items():
        g = [e[7] for e in lst]
        beat = [abs(e[7]) > e[17] for e in lst if e[17]]
        summ[sym] = {'gn': len(g), 'gag': r2(mean([abs(x) for x in g])), 'gup': sum(1 for x in g if x > 0),
                     'gdn': sum(1 for x in g if x < 0), 'gbeat': round(100 * sum(beat) / len(beat)) if beat else None}
    return len(ev), summ


# ---------------------------------------------------------------- scanner

def pct_rank(hist, x):
    if not hist:
        return None
    return 100.0 * sum(1 for h in hist if h <= x) / len(hist)


def hv(closes, n=20):
    if len(closes) < n + 1:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - n, len(closes))]
    return st.pstdev(rets) * math.sqrt(252) * 100


def scanner(iv, px, results, res_sum, tdays, today):
    tset = set(tdays)
    rows = []
    for sym, data in iv.items():
        daily = data['daily']
        days = sorted(daily)
        if not days or (today - dt.date.fromisoformat(days[-1])).days > 30:
            continue
        cur = daily[days[-1]]
        hist = [daily[d] for d in days[-252:]]
        ivr = pct_rank(hist, cur)
        prow = px.get(sym) or []
        closes = [r[4] for r in prow]
        spot = closes[-1] if closes else None
        raw = data['raw']
        if raw.get('px'):
            spot = raw['px'][-1][1]
        h20 = hv(closes) if closes else None
        exp = next_expiry(today, tdays)
        dte = max(0, (exp - today).days)
        nxt = [d for d, _ in results.get(sym, []) if d >= today]
        nres = nxt[0] if nxt else None
        res_before_exp = bool(nres and nres <= exp)
        T = max(dte, 1) / 365
        em = spot * cur / 100 * math.sqrt(T) if spot else None          # 1-SD expected move to expiry
        st_approx = 0.8 * spot * cur / 100 * math.sqrt(T) if spot else None  # ATM straddle ~ 0.8*S*IV*sqrt(T)
        st_live = raw['st'][-1][1] if raw.get('st') else None

        # --- patterns from history
        # 1) intraday: 9:30 vs close of the same day
        am = data['am']
        intr = [daily[d] - am[d] for d in days if d in am and daily[d] != am[d]]
        # hourly profile (only from live data): avg (slot - 9:30)
        prof = {}
        for sl in SLOTS[1:]:
            diffs = [v - am[d] for d, v in data['slots'].get(sl, {}).items() if d in am and d >= LIVE_START]
            if len(diffs) >= 3:
                prof[sl] = r2(mean(diffs))
        # 2) day of month: avg IV vs that month's average
        by_dom, by_mon = defaultdict(list), defaultdict(list)
        month_avg = defaultdict(list)
        for d in days:
            month_avg[d[:7]].append(daily[d])
        mavg = {k: mean(v) for k, v in month_avg.items()}
        year_avg = defaultdict(list)
        for k, v in mavg.items():
            year_avg[k[:4]].append(v)
        yavg = {k: mean(v) for k, v in year_avg.items()}
        for d in days:
            by_dom[int(d[8:])].append(daily[d] - mavg[d[:7]])
        for k, v in mavg.items():
            if len(month_avg[k]) >= 10:
                by_mon[int(k[5:])].append(v - yavg[k[:4]])
        dom = {k: r2(mean(v)) for k, v in sorted(by_dom.items()) if len(v) >= 5}
        mon = {k: r2(mean(v)) for k, v in sorted(by_mon.items()) if len(v) >= 2}
        # 3) IV by trading days to expiry: avg daily change
        by_dte = defaultdict(list)
        prev = None
        for d in days:
            dd = dt.date.fromisoformat(d)
            if prev is not None:
                e = next_expiry(dd, tdays)
                k = sum(1 for x in tdays[bisect.bisect_left(tdays, dd):bisect.bisect_right(tdays, e)]) - 1
                if 0 <= k <= 22:
                    by_dte[k].append(daily[d] - prev)
            prev = daily[d]
        dte_prof = {k: r2(mean(v)) for k, v in sorted(by_dte.items()) if len(v) >= 5}

        # 4) similar scenario: same IV-rank bucket, same "result within next 10 trading days" state
        close_by = {dt.date.fromisoformat(r[0]): r[4] for r in prow}
        res_dates = [d for d, _ in results.get(sym, [])]
        def res_soon(dd):
            j = bisect.bisect_left(res_dates, dd)
            if j >= len(res_dates):
                return False
            k = bisect.bisect_left(tdays, dd)
            return k + 10 < len(tdays) and res_dates[j] <= tdays[k + 10]
        cur_bucket = int(min(ivr, 99.9) // 20) if ivr is not None else None
        cur_res = bool(nres and nres <= (tdays[-1] if tdays else today) + dt.timedelta(days=14))
        sim = []
        for idx in range(252, len(days) - 5):
            d0 = days[idx]
            v0 = daily[d0]
            win = [daily[x] for x in days[idx - 252:idx]]
            b = int(min(pct_rank(win, v0), 99.9) // 20)
            dd0 = dt.date.fromisoformat(d0)
            if b != cur_bucket or res_soon(dd0) != cur_res:
                continue
            d5 = days[idx + 5]
            dd5 = dt.date.fromisoformat(d5)
            out = {'div': daily[d5] - v0}
            c0, c5 = close_by.get(dd0), close_by.get(dd5)
            if c0 and c5:
                implied = v0 / 100 * math.sqrt(5 / 252)
                out['ratio'] = abs(math.log(c5 / c0)) / implied if implied else None
                out['ret'] = (c5 / c0 - 1) * 100
            sim.append(out)
        sim_n = len(sim)
        p_iv_down = 100 * sum(1 for s_ in sim if s_['div'] < 0) / sim_n if sim_n else None
        avg_div = mean([s_['div'] for s_ in sim])
        rat = [s_['ratio'] for s_ in sim if s_.get('ratio') is not None]
        p_calm = 100 * sum(1 for x in rat if x < 1) / len(rat) if rat else None
        rets = [s_['ret'] for s_ in sim if s_.get('ret') is not None]
        p_up = 100 * sum(1 for x in rets if x > 0) / len(rets) if rets else None

        # trend for synthetic bias
        ma20 = mean(closes[-20:]) if len(closes) >= 20 else None
        ma50 = mean(closes[-50:]) if len(closes) >= 50 else None
        mom20 = (closes[-1] / closes[-21] - 1) * 100 if len(closes) >= 21 else None

        # --- signals with reasons (rules are transparent so the user can judge)
        sig, why = [], []
        rs = res_sum.get(sym, {})
        rich = h20 is None or cur / h20 >= 1.1      # options expensive vs actual movement
        cheap = h20 is None or cur / h20 <= 1.0
        if ivr is not None and ivr >= 70 and rich and not res_before_exp and (p_iv_down or 0) >= 55:
            sig.append('SHORT STRADDLE')
            why.append(['IV is above %d%% of the last year, no result before expiry; in %d similar cases IV fell within 5 days %d%% of the time' % (ivr, sim_n, p_iv_down),
                        'IV 1 વર્ષના %d%% થી ઉપર, એક્સપાયરી પહેલા રિઝલ્ટ નથી, આવા %d કેસમાં %d%% વાર 5 દિવસમાં IV ઘટી' % (ivr, sim_n, p_iv_down)])
            if (p_calm or 0) >= 55 and em:
                sig.append('SHORT STRANGLE %s / %s' % (round(spot - em), round(spot + em)))
                why.append(['In %d%% of cases the price moved less than IV implied' % p_calm, '%d%% કેસમાં ભાવ IV ના અંદાજ કરતાં ઓછો હાલ્યો' % p_calm])
        if ivr is not None and ivr <= 15 and cheap and (res_before_exp or (p_iv_down is not None and p_iv_down <= 35 and sim_n >= 20)):
            sig.append('LONG STRADDLE')
            why.append(['IV is cheap (%d%% percentile)%s' % (ivr, ', result is before expiry' if res_before_exp else ', in %d similar cases IV rose within 5 days %d%% of the time' % (sim_n, 100 - p_iv_down)),
                        'IV સસ્તી (%d%% પર્સેન્ટાઇલ)%s' % (ivr, ', એક્સપાયરી પહેલા રિઝલ્ટ છે' if res_before_exp else ', આવા %d કેસમાં %d%% વાર 5 દિવસમાં IV વધી' % (sim_n, 100 - p_iv_down))])
        if nres and rs.get('ramp') is not None and rs['ramp'] > 1 and 5 <= (nres - today).days <= 21:
            sig.append('PRE-RESULT LONG VEGA')
            why.append(['In recent results IV rose by +%s on average in the 5 days before the result' % rs['ramp'], 'છેલ્લા રિઝલ્ટમાં રિઝલ્ટ પહેલા 5 દિવસમાં IV સરેરાશ +%s વધી' % rs['ramp']])
        if nres and rs.get('crush') is not None and rs['crush'] < -2 and 0 <= (nres - today).days <= 3:
            why.append(['After results IV changes by %s on average, but the price moves %s%% on average' % (rs['crush'], rs.get('mv')), 'રિઝલ્ટ પછી IV સરેરાશ %s ઘટે છે, પણ ભાવ સરેરાશ %s%% હાલે છે' % (rs['crush'], rs.get('mv'))])
            sig.append('RESULT IV CRUSH')
        if ma20 and ma50 and mom20 is not None:
            if closes[-1] > ma20 > ma50 and mom20 > 6:
                sig.append('LONG SYNTHETIC (trend)')
                why.append(['Price above its 20- and 50-day averages, +%.1f%% in 20 days' % mom20, 'ભાવ 20 અને 50 દિવસની એવરેજ ઉપર, 20 દિવસમાં +%.1f%%' % mom20])
            elif closes[-1] < ma20 < ma50 and mom20 < -6:
                sig.append('SHORT SYNTHETIC (trend)')
                why.append(['Price below its 20- and 50-day averages, %.1f%% in 20 days' % mom20, 'ભાવ 20 અને 50 દિવસની એવરેજ નીચે, 20 દિવસમાં %.1f%%' % mom20])

        rows.append({
            's': sym, 'iv': cur, 'ivr': r2(ivr), 'hv': r2(h20), 'ivhv': r2(cur / h20) if h20 else None,
            'spot': spot, 'exp': exp.isoformat(), 'dte': dte, 'em': r2(em),
            'sta': r2(st_approx), 'stl': st_live, 'res': nres.isoformat() if nres else None,
            'rbe': res_before_exp, 'intr': r2(mean(intr)), 'intrdn': r2(100 * sum(1 for x in intr if x < 0) / len(intr)) if intr else None,
            'prof': prof, 'dom': dom, 'mon': mon, 'dtep': dte_prof,
            'simn': sim_n, 'pdn': r2(p_iv_down), 'div': r2(avg_div), 'pcalm': r2(p_calm), 'pup': r2(p_up),
            'mom': r2(mom20), 'sig': sig, 'why': why, 'rs': rs,
        })
    rows.sort(key=lambda r: (-len(r['sig']), r['s']))
    dump('scanner.json', {'today': today.isoformat(), 'rows': rows})


def main():
    today = dt.datetime.now(IST).date()
    iv, px = load_iv(), load_px()
    # trading calendar: NIFTY price dates (fallback: IV dates), then future weekdays
    base = px.get('NIFTY') or []
    tdays = sorted({dt.date.fromisoformat(r[0]) for r in base} |
                   {dt.date.fromisoformat(d) for d in (iv.get('NIFTY') or {}).get('daily', {})})
    d = (tdays[-1] if tdays else today) + dt.timedelta(days=1)
    while d <= today + dt.timedelta(days=120):
        if d.weekday() < 5:
            tdays.append(d)
        d += dt.timedelta(days=1)
    fo = set(iv) | set(px)
    results = {k: v for k, v in load_results(today).items() if k in fo}   # F&O scripts only
    movement(px, today)
    sector_moves(px, today)
    n_gap, gsum = gap_scanner(results, px, iv, tdays, today)
    res_sum = results_pages(results, px, iv, tdays, today, gsum)
    scanner(iv, px, results, res_sum, tdays, today)
    print('result IV dashboard: %d results' % result_iv(results, px, iv, tdays, today))
    print('gap scanner: %d past results' % n_gap)
    print('analytics: iv %d, px %d, result symbols %d' % (len(iv), len(px), len(results)))
    firsts = sorted(r[0][0][:4] for r in px.values() if r)
    if firsts:
        from collections import Counter
        print('price history starts (year: scripts):', dict(sorted(Counter(firsts).items())))
        print('NIFTY from', (px.get('NIFTY') or [['-']])[0][0], 'days', len(px.get('NIFTY') or []))


if __name__ == '__main__':
    main()
