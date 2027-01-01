"""Excel-style sheets for the website: VOL, JODI and Movement, one row per script, one column per date.

  VOL      closing ATM IV. Old days: your AIO Excel 'VOLL' sheet (bhavcopy closing IV). Days it does not
           have: the closing reading saved by this site (Excel 3:30 PM entry, live 3:25 PM).
  JODI     monthly (current month) ATM straddle CE + PE as % of the price. Old days: AIO Excel 'JODI'
           sheet. New days: the 3:25 PM straddle and price saved by the live collector.
  MOVEMENT daily movement %. Old days: AIO Excel 'Sheet2'. New days: true range of the day
           = max(High - Low, High - prev Close, prev Close - Low) / Close x 100 (same formula as the
           Excel 'VOL' sheet), from the daily candles.

Inputs : docs/data/old/{vol,jodi,move}.json (tools/import_old_aio.py), docs/data/sym/*.json, docs/data/px/*.json
Outputs: docs/data/grid/<k>.json          years, update time, summary columns per script
                                          (and 'cnt', how many values each script has, for the days choice on the page)
         docs/data/grid/<k>_<year>.json   {dates, rows: [[script, sector, [value per date], [result column numbers]]]}
         docs/data/sheets/<K>_Sheet.xlsx  the whole sheet laid out like the Excel (scripts x dates)
A file is rewritten only when its content changed.
"""
import bisect, datetime as dt, glob, json, os

import xlsxwriter

from build_analytics import fo_now, load_results, true_range

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
MOVE_FROM = '2019-01-01'
OLD_SHEET = 'HISTORICAL'   # Excel tab with the scripts that left F&O
KINDS = {
    'vol': {'title': 'VOL', 'sum': [('Last', 'last'), ('Avg 60', ('avg', 60)), ('Min 60', ('min', 60)), ('Max 60', ('max', 60))]},
    'jodi': {'title': 'JODI', 'sum': [('Last', 'last'), ('Avg 20', ('avg', 20)), ('Min 60', ('min', 60)), ('Max 60', ('max', 60))]},
    'jodif': {'title': 'JODI_FAR', 'sum': [('Last', 'last'), ('Avg 20', ('avg', 20)), ('Min 60', ('min', 60)), ('Max 60', ('max', 60))]},
    'move': {'title': 'MOVEMENT', 'sum': [('Last', 'last'), ('Avg 2', ('avg', 2)), ('Avg 5', ('avg', 5)), ('Avg 10', ('avg', 10)), ('Avg 20', ('avg', 20))]},
}


def load_json(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p) as f:
        return json.load(f)


def write_if_changed(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path) as f:
            if f.read() == text:
                return False
    with open(path, 'w') as f:
        f.write(text)
    return True


def series_vol(old, syms):
    out = {s: dict(v) for s, v in old.items()}
    for d in syms:
        s = d['symbol']
        for ts, v in d.get('iv', []):
            if ts[11:16] == '15:25':
                out.setdefault(s, {}).setdefault(ts[:10], v)   # the AIO Excel value wins where it exists
    return out


def series_jodi(old, syms, key='st'):
    """straddle % of the price per day: key 'st' = current month, 'stx' = far month (saved in the
    last 15 days before the current-month expiry, from the most traded strike near ATM)"""
    out = {s: dict(v) for s, v in old.items()}
    for d in syms:
        st, px = {}, {}
        for ts, v in d.get(key, []):
            st[ts] = v
        for ts, v in d.get('px', []):
            px[ts] = v
        best = {}   # day -> (slot, value); 15:25 if saved, else the last slot with both numbers
        for ts in sorted(set(st) & set(px)):
            if st[ts] and px[ts]:
                best[ts[:10]] = round(st[ts] / px[ts] * 100, 2)
        for day, v in best.items():
            out.setdefault(d['symbol'], {}).setdefault(day, v)
    return out


def series_move(old, pxs):
    out = {s: dict(v) for s, v in old.items()}
    for d in pxs:
        rows = [r for r in d['d'] if r[4]]
        for i in range(1, len(rows)):
            day, _, h, l, c = rows[i][:5]
            p = rows[i - 1][4]
            if day < MOVE_FROM:
                continue
            tr = true_range(h, l, c, p)
            if tr is None:
                continue
            out.setdefault(d['symbol'], {}).setdefault(day, round(tr, 2))
    return out


def summary(vals, spec):
    out = []
    for _, how in spec:
        if how == 'last':
            out.append(vals[-1] if vals else None)
            continue
        fn, n = how
        xs = vals[-n:]
        if not xs:
            out.append(None)
        elif fn == 'avg':
            out.append(round(sum(xs) / len(xs), 2))
        else:
            out.append(min(xs) if fn == 'min' else max(xs))
    return out


def result_days(days, res):
    """script -> set of sheet dates that were a result day. A result on a holiday / weekend
    marks the next date of the sheet (same as D0 on the Results page)."""
    out = {}
    for s, evs in (res or {}).items():
        for d, _ in evs:
            i = bisect.bisect_left(days, d.isoformat())
            if i < len(days) and (dt.date.fromisoformat(days[i]) - d).days <= 4:
                out.setdefault(s, set()).add(days[i])
    return out


def build_kind(k, ser, sec, res=None):
    spec = KINDS[k]
    ser = {s: v for s, v in ser.items() if v}
    days = sorted({d for v in ser.values() for d in v})
    if not days:
        return None
    last_day = days[-1]
    recent = (dt.date.fromisoformat(last_day) - dt.timedelta(days=45)).isoformat()
    # current scripts first (same order as the Excel: indices on top), scripts that left F&O (historical) after them
    fo = fo_now()
    live = {s for s in ser if (s in fo if fo else max(ser[s]) >= recent)}
    def order(s):
        return (s not in live, sec.get(s) != 'INDX', s)
    syms = sorted(ser, key=order)
    years = sorted({d[:4] for d in days})
    rday = result_days(days, res)
    changed = 0
    for y in years:
        yd = [d for d in days if d[:4] == y]
        rows = [[s, sec.get(s, ''), [ser[s].get(d) for d in yd], [j for j, d in enumerate(yd) if d in rday.get(s, ())]]
                for s in syms if any(d[:4] == y for d in ser[s])]
        txt = json.dumps({'k': k, 'y': y, 'dates': yd, 'rows': rows}, separators=(',', ':'))
        changed += write_if_changed(os.path.join(DATA, 'grid', '%s_%s.json' % (k, y)), txt)
    sums = {s: summary([ser[s][d] for d in sorted(ser[s])], spec['sum']) for s in syms}
    idx = {'k': k, 'years': years, 'from': days[0], 'to': last_day, 'sumh': [h for h, _ in spec['sum']], 'sum': sums,
           'live': [s for s in syms if s in live], 'cnt': {s: len(ser[s]) for s in syms}}
    old_idx = load_json(os.path.join(DATA, 'grid', k + '.json'), {})
    if changed or {x: y for x, y in old_idx.items() if x != 'upd'} != idx:
        idx['upd'] = dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M')
        write_if_changed(os.path.join(DATA, 'grid', k + '.json'), json.dumps(idx, separators=(',', ':')))
        excel(k, ser, syms, days, sec, sums, rday, live)
    elif not os.path.exists(os.path.join(DATA, 'sheets', '%s_Sheet.xlsx' % spec['title'])):
        excel(k, ser, syms, days, sec, sums, rday, live)
    print('grid %s: %d scripts, %d dates (%s to %s), %d year files changed' % (k, len(syms), len(days), days[0], last_day, changed))
    return {'file': '%s_Sheet.xlsx' % spec['title'], 'rows': len(syms), 'scripts': len(syms), 'from': days[0], 'to': last_day,
            'dates': len(days)}


def excel(k, ser, syms, days, sec, sums, rday=None, live=None):
    """first sheet = scripts in F&O now, second sheet HISTORICAL = scripts that left F&O"""
    spec = KINDS[k]
    name = '%s_Sheet.xlsx' % spec['title']
    out = os.path.join(DATA, 'sheets')
    os.makedirs(out, exist_ok=True)
    tmp = os.path.join(out, name + '.tmp')
    wb = xlsxwriter.Workbook(tmp, {'constant_memory': True})
    hd = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1, 'align': 'center'})
    hdd = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1, 'align': 'center', 'num_format': 'dd-mm-yy'})
    num = wb.add_format({'num_format': '0.00'})
    sm = wb.add_format({'num_format': '0.00', 'bg_color': '#FFF2CC'})
    # result day of that script: purple box, so the downloaded sheet shows on which date the result came
    rs = wb.add_format({'num_format': '0.00', 'bg_color': '#D9C3F0', 'bold': True, 'border': 2, 'border_color': '#7030A0'})
    rday = rday or {}
    nsum = len(spec['sum'])
    c0 = 2 + nsum
    parts = [(spec['title'], [s for s in syms if live is None or s in live])]
    parts.append((OLD_SHEET, [s for s in syms if s not in set(parts[0][1])]))
    for title, part in parts:
        if not part and title == OLD_SHEET:
            continue
        ws = wb.add_worksheet(title)
        ws.set_column(0, 0, 15)
        ws.set_column(1, 1, 11)
        ws.set_column(2, c0 - 1, 8)
        ws.set_column(c0, c0 + len(days), 7.5)
        ws.write_row(0, 0, ['Script', 'Sector'] + [h for h, _ in spec['sum']], hd)
        for j, d in enumerate(days):
            ws.write_datetime(0, c0 + j, dt.datetime.strptime(d, '%Y-%m-%d'), hdd)
        ws.freeze_panes(1, c0)
        for i, s in enumerate(part, start=1):
            ws.write_string(i, 0, s)
            if sec.get(s):
                ws.write_string(i, 1, sec[s])
            for j, v in enumerate(sums[s]):
                if v is not None:
                    ws.write_number(i, 2 + j, v, sm)
            row, rd = ser[s], rday.get(s, ())
            for j, d in enumerate(days):
                v = row.get(d)
                if v is not None:
                    ws.write_number(i, c0 + j, v, rs if d in rd else num)
                elif d in rd:
                    ws.write_blank(i, c0 + j, None, rs)
        ws.autofilter(0, 0, len(part), c0 - 1)
    info = wb.add_worksheet('Info')
    info.set_column(0, 0, 120)
    for i, line in enumerate(NOTES[k]):
        info.write_string(i, 0, line)
    wb.close()
    os.replace(tmp, os.path.join(out, name))


RES_NOTE = ('Purple box with a thick border = result day of that script (NSE / BSE / your Excel result dates; '
            'a result on a holiday marks the next trading day).')

OLD_NOTE = 'Tab HISTORICAL = scripts that are no longer in F&O, with all their saved data.'

NOTES = {
    'vol': ['GSKK VolEdge - VOL sheet: closing ATM IV of every script, date-wise (same layout as your Excel).',
            'Up to 06-11-2026: your AIO Excel VOLL sheet (bhavcopy closing IV).',
            'Other days: closing IV saved by the site (your Excel 3:30 PM entry; from 21-12-2026 the live 3:25 PM reading).',
            'Yellow columns: Last value and the Avg / Min / Max of the last 60 values. Rebuilt after every IV run.',
            RES_NOTE, OLD_NOTE],
    'jodi': ['GSKK VolEdge - JODI sheet: current-month ATM straddle (CE + PE) as % of the price, date-wise.',
             'Up to 06-11-2026: your AIO Excel JODI sheet (x 100, so 2.10 = 2.10 % of the price).',
             'From 21-12-2026: ATM straddle and price saved by the live collector at 3:25 PM.',
             'Blank = not saved for that day (07-11-2026 to 18-12-2026 has no straddle data).',
             'Yellow columns: Last value, Avg of the last 20, Min / Max of the last 60. Rebuilt after every IV run.',
             RES_NOTE, OLD_NOTE],
    'jodif': ['GSKK VolEdge - FAR MONTH JODI sheet: next-month straddle (CE + PE) as % of the price, date-wise.',
              'Saved by the live collector from 21-12-2026, only in the last 15 days before the current-month expiry.',
              'The strike is the most traded one near ATM (round figure strikes usually), so the IV / straddle is a real traded price.',
              'Yellow columns: Last value, Avg of the last 20, Min / Max of the last 60. Rebuilt after every IV run.',
              RES_NOTE, OLD_NOTE],
    'move': ['GSKK VolEdge - MOVEMENT sheet: daily movement % of every script, date-wise, from 2019.',
             'Up to 06-11-2026: your AIO Excel Sheet2.',
             'Other days: true range = max(High - Low, High - prev Close, prev Close - Low) / Close x 100 from the daily candles',
             '(same formula as your Excel VOL sheet; your Excel used futures prices, the site uses the cash price).',
             'Yellow columns: Last value and the average of the last 2 / 5 / 10 / 20 days. Rebuilt after the 4 PM daily run.',
             RES_NOTE, OLD_NOTE],
}


def build(kinds=('vol', 'jodi', 'jodif', 'move'), sec=None):
    sec = sec or {}
    old = {k: load_json(os.path.join(DATA, 'old', k + '.json'), {}) for k in KINDS}
    syms = [load_json(p) for p in sorted(glob.glob(os.path.join(DATA, 'sym', '*.json')))]
    out = {}
    try:
        res = load_results(dt.datetime.now(IST).date())
    except Exception as e:      # the sheets still build without the result marks
        print('result dates not loaded', e)
        res = {}
    if 'vol' in kinds:
        out['vol'] = build_kind('vol', series_vol(old['vol'], syms), sec, res)
    if 'jodi' in kinds:
        out['jodi'] = build_kind('jodi', series_jodi(old['jodi'], syms), sec, res)
    if 'jodif' in kinds:
        out['jodif'] = build_kind('jodif', series_jodi({}, syms, 'stx'), sec, res)
    if 'move' in kinds:
        pxs = [load_json(p) for p in sorted(glob.glob(os.path.join(DATA, 'px', '*.json')))]
        out['move'] = build_kind('move', series_move(old['move'], pxs), sec, res)
    for k in list(out):
        if out[k]:
            p = os.path.join(DATA, 'sheets', out[k]['file'])
            out[k]['kb'] = round(os.path.getsize(p) / 1024) if os.path.exists(p) else None
    return out


if __name__ == '__main__':
    from build_sheets import load_sectors
    print(json.dumps(build(sec=load_sectors())))
