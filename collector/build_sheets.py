"""Two Excel sheets, rebuilt from all saved data after every run (download from the Excel Sheets page).

  docs/data/sheets/IV_History.xlsx        ATM IV of every script, one row per script per day:
                                          9:30 AM, 12:00 PM and 3:25 PM (Excel data since 2022 + live collector)
  docs/data/sheets/Movement_<YEAR>.xlsx   daily Open/High/Low/Close, Chg % and Range % of every script, one file
                                          per year from 2011 (all years in one file would pass Excel's 10 lakh row
                                          limit). A year file is rewritten only when its data changed.
  docs/data/sheets/info.json              last date, rows and file size of every file (shown on the page)

Usage: python collector/build_sheets.py          -> both sheets
       python collector/build_sheets.py iv       -> only the IV sheet (after every IV slot)
Newest day is on top. Every value comes from the saved files; nothing is estimated.
"""
import csv, datetime as dt, glob, hashlib, json, os, sys

import xlsxwriter

from build_analytics import in_fo, true_range

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
OUT = os.path.join(DATA, 'sheets')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
LIVE_START = '2026-12-21'   # days before this come from the Excel: morning IV at 10:00 AM, closing ATM IV at 3:30 PM
OLD_NOTE = 'Sheet HISTORICAL = scripts that are no longer in F&O, with all their saved data.'
SPLIT_CHG = 30   # a close-to-close move this big is almost always a split/bonus: Chg % left blank (same as Sector page)


def load_sectors():
    out = {}
    for name in ('sectors_extra.csv', 'sectors.csv'):   # sectors.csv (from the Excel) wins
        p = os.path.join(ROOT, 'data', name)
        if os.path.exists(p):
            with open(p) as f:
                for r in csv.DictReader(f):
                    if r.get('symbol') and r.get('sector'):
                        out[r['symbol'].strip().upper()] = r['sector'].strip().upper()
    return out


def load(folder):
    for p in sorted(glob.glob(os.path.join(DATA, folder, '*.json'))):
        with open(p) as f:
            yield json.load(f)


def iv_rows():
    """[(date, symbol, morning, noon, closing, times)].
    Live days: 9:30 AM / 12:00 PM / 3:25 PM. Excel days (before LIVE_START): 10:00 AM and closing 3:30 PM
    (saved under the 09:30 / 15:25 keys); a middle Excel column, if any, is used as 12 PM.
    On a live day without a 12:00 reading the 12:30 reading is used. 'times' says which."""
    rows = []
    for d in load('sym'):
        days = {}
        for ts, v in d.get('iv', []):
            days.setdefault(ts[:10], {})[ts[11:16]] = v
        for day, sl in days.items():
            noon, noon_t = sl.get('12:00'), '12:00'
            if noon is None and sl.get('12:30') is not None:
                noon, noon_t = sl['12:30'], '12:30'
            a, c = sl.get('09:30'), sl.get('15:25')
            if a is None and noon is None and c is None:
                continue
            if day < LIVE_START:
                times = '10:00 / %s3:30 (Excel)' % ('mid / ' if noon is not None else '')
            else:
                times = '9:30 / %s / 3:25' % (noon_t if noon is not None else '-')
            rows.append((day, d['symbol'], a, noon, c, times))
    rows.sort(key=lambda r: r[1])
    rows.sort(key=lambda r: r[0], reverse=True)   # newest day first, scripts A-Z inside a day
    return rows


def move_rows():
    """[(date, symbol, o, h, l, c, prev_close, chg %, range %, volume)]"""
    rows = []
    for d in load('px'):
        prev = None
        for r in d['d']:
            day, o, h, l, c = r[0], r[1], r[2], r[3], r[4]
            vol = r[5] if len(r) > 5 else None
            if not c:
                continue
            chg = round((c / prev - 1) * 100, 2) if prev else None
            if chg is not None and abs(chg) >= SPLIT_CHG:
                chg = None
            rng = true_range(h, l, c, prev)
            rng = round(rng, 2) if rng is not None else None
            rows.append((day, d['symbol'], o, h, l, c, prev, chg, rng, vol or None))
            prev = c
    rows.sort(key=lambda r: r[1])
    rows.sort(key=lambda r: r[0], reverse=True)
    return rows


def write(name, title, note, head, widths, rows, fmt_cols):
    """fmt_cols: column index -> 'num' | 'pct' | 'int' | 'date'. Scripts that left F&O go to a second sheet, HISTORICAL"""
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, name + '.tmp')
    wb = xlsxwriter.Workbook(tmp, {'constant_memory': True, 'strings_to_numbers': False})
    bold = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1, 'align': 'center'})
    fm = {'num': wb.add_format({'num_format': '0.00'}), 'pct': wb.add_format({'num_format': '0.00'}),
          'int': wb.add_format({'num_format': '#,##0'}), 'date': wb.add_format({'num_format': 'dd-mm-yyyy'})}
    use = in_fo()
    parts = [(title[:31], [r for r in rows if use(r[1])]), ('HISTORICAL', [r for r in rows if not use(r[1])])]
    for tab, part in parts:
        if not part and tab == 'HISTORICAL':
            continue
        ws = wb.add_worksheet(tab)
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)
        ws.write_row(0, 0, head, bold)
        ws.freeze_panes(1, 2)
        for ri, r in enumerate(part, start=1):
            for ci, v in enumerate(r):
                if v is None or v == '':
                    continue
                kind = fmt_cols.get(ci)
                if kind == 'date':
                    ws.write_datetime(ri, ci, dt.datetime.strptime(v, '%Y-%m-%d'), fm['date'])
                elif kind:
                    ws.write_number(ri, ci, v, fm[kind])
                else:
                    ws.write_string(ri, ci, v)
        ws.autofilter(0, 0, max(1, len(part)), len(head) - 1)
    info = wb.add_worksheet('Info')
    info.set_column(0, 0, 110)
    for i, line in enumerate(note):
        info.write_string(i, 0, line)
    wb.close()
    os.replace(tmp, os.path.join(OUT, name))
    return {'file': name, 'rows': len(rows), 'from': rows[-1][0] if rows else None,
            'to': rows[0][0] if rows else None, 'scripts': len({r[1] for r in rows}),
            'kb': round(os.path.getsize(os.path.join(OUT, name)) / 1024)}


def build_iv(sec):
    rows = iv_rows()
    data = [(r[0], r[1], sec.get(r[1], ''), r[2], r[3], r[4],
             round(r[4] - r[2], 2) if r[2] is not None and r[4] is not None else None, r[5]) for r in rows]
    return write('IV_History.xlsx', 'ATM IV',
                 ['GSKK VolEdge - ATM IV history (current-month ATM, average of CE and PE IV)',
                  'Days before 21-12-2026: from your Excel. Morning IV = 10:00 AM, Closing IV = closing ATM IV at 3:30 PM.',
                  'From 21-12-2026: Angel One live collector. Morning = 9:30 AM, 12 PM = 12:00, Closing = 3:25 PM.',
                  'Column "Times" shows the times of each row. On a live day without a 12:00 reading the 12:30 reading is used.',
                  'Blank = no reading saved for that time. Change = Closing IV - Morning IV.',
                  OLD_NOTE,
                  'Rebuilt automatically after every IV run. Newest day on top; use the filter arrows on row 1.'],
                 ['Date', 'Script', 'Sector', 'Morning IV', '12 PM IV', 'Closing IV', 'Change (Close - Morning)', 'Times'],
                 [12, 16, 12, 11, 11, 11, 20, 24], data,
                 {0: 'date', 3: 'num', 4: 'num', 5: 'num', 6: 'num'})


def build_moves(sec, old):
    """one file per year; old = info['move'] of the last run, to skip years whose data did not change"""
    by_year = {}
    for r in move_rows():
        by_year.setdefault(r[0][:4], []).append((r[0], r[1], sec.get(r[1], '')) + r[2:])
    use = in_fo()
    prev = {x['year']: x for x in old or [] if isinstance(x, dict) and 'year' in x}
    out = []
    for year in sorted(by_year, reverse=True):
        data = by_year[year]
        left = sorted({r[1] for r in data if not use(r[1])})
        h = hashlib.md5(repr((data, left) if left else data).encode()).hexdigest()
        name = 'Movement_%s.xlsx' % year
        p = prev.get(year)
        if p and p.get('hash') == h and os.path.exists(os.path.join(OUT, name)):
            out.append(p)
            continue
        meta = write(name, 'Movement %s' % year,
                     ['GSKK VolEdge - daily movement of every NSE F&O script in %s (Angel One daily candles)' % year,
                      'Chg % = Close / previous Close - 1. True Range % = max(High - Low, High - prev Close, prev Close - Low) / Close x 100 (same as the Movement page).',
                      'Chg % is left blank on a day with a 30 % or bigger jump (almost always a split or bonus).',
                      OLD_NOTE,
                      'One file per year from 2011. The current year is rebuilt after the 4 PM daily run.',
                      'Newest day on top; use the filter arrows on row 1.'],
                     ['Date', 'Script', 'Sector', 'Open', 'High', 'Low', 'Close', 'Prev Close', 'Chg %', 'True Range %', 'Volume'],
                     [12, 16, 12, 10, 10, 10, 10, 11, 9, 9, 14], data,
                     {0: 'date', 3: 'num', 4: 'num', 5: 'num', 6: 'num', 7: 'num', 8: 'pct', 9: 'pct', 10: 'int'})
        meta.update(year=year, hash=h)
        out.append(meta)
    keep = {x['file'] for x in out}
    for p in glob.glob(os.path.join(OUT, 'Movement_*.xlsx')):
        if os.path.basename(p) not in keep:
            os.remove(p)
    return out


def main(which):
    sec = load_sectors()
    path = os.path.join(OUT, 'info.json')
    info = {}
    if os.path.exists(path):
        with open(path) as f:
            info = json.load(f)
    info['iv'] = build_iv(sec)
    if which != 'iv':
        info['move'] = build_moves(sec, info.get('move'))
    # Excel-style VOL / JODI / MOVEMENT sheets (script x date), see build_grids.py
    from build_grids import build
    grids = info.get('grid') or {}
    grids.update({k: v for k, v in build(('vol', 'jodi', 'jodif') if which == 'iv' else ('vol', 'jodi', 'jodif', 'move'), sec).items() if v})
    info['grid'] = grids
    info['upd'] = dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M')
    with open(path, 'w') as f:
        json.dump(info, f, separators=(',', ':'))
    print('sheets', json.dumps(info))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'all')
