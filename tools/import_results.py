"""One-time import of past result dates from the Excel 'Sheet1' (2016 onwards) and 'RESULT ' sheet.

Usage: python tools/import_results.py "KASHYAP MY EXCEL.xlsx"
Writes data/result_history.csv (symbol,date,note,source).
"""
import calendar, csv, datetime as dt, os, re, statistics, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from import_excel import read_rows, sheet_path, excel_date, ROOT

MONTHS = {m.upper(): i for i, m in enumerate(calendar.month_abbr) if m}
MONTHS.update({'APRIL': 4, 'JUNE': 6, 'JULY': 7, 'SEPT': 9})


def month_of(h):
    h = (h or '').strip().upper()
    if '/' in h:
        return None
    return MONTHS.get(h) or MONTHS.get(h[:3])


def parse_cell(v, year, month):
    note = ''
    s = str(v).strip()
    if re.fullmatch(r'\d+(\.\d+)?', s):
        x = float(s)
        if x > 30000:
            return excel_date(x), note
        if 1 <= x <= 31 and year and month:
            try:
                return dt.date(year, month, int(x)), note
            except ValueError:
                return None, note
        return None, note
    up = s.upper()
    if 'AF' in up or 'AFTER' in up:
        note = 'after market'
    m = re.search(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})', s)
    if m:
        d, mo, y = map(int, m.groups())
        y += 2000 if y < 100 else 0
        tm = re.search(r'(\d{1,2}:\d{2}\s*[AP]M)', up)
        if tm:
            note = tm.group(1)
        try:
            return dt.date(y, mo, d), note
        except ValueError:
            return None, note
    m = re.match(r'(\d{1,2})\b', s)
    if m and year and month:
        try:
            return dt.date(year, month, int(m.group(1))), note
        except ValueError:
            pass
    return None, note


def main(xlsx):
    z = zipfile.ZipFile(xlsx)
    rows = read_rows(z, sheet_path(z, 'Sheet1'), 400)
    years = {c: int(float(v)) for c, v in rows[1].items() if c >= 3 and re.fullmatch(r'\d{4}(\.0)?', v)}
    month_hdr = rows[3]
    def year_for(c):
        ks = [k for k in years if k <= c]
        return years[max(ks)] if ks else None
    found = {}   # (sym, date) -> (note, source)
    per_col = {}
    for r in sorted(rows):
        if r < 4 or 1 not in rows[r]:
            continue
        sym = rows[r][1].strip().upper()
        for c, v in rows[r].items():
            if c < 3 or not str(v).strip() or str(v).strip().upper() == sym:
                continue
            d, note = parse_cell(v, year_for(c), month_of(month_hdr.get(c)))
            if d and 2015 <= d.year <= 2030:
                per_col.setdefault(c, []).append((sym, d, note))
    for c, items in per_col.items():
        med = statistics.median(d.year + d.month / 12 for _, d, _ in items)
        for sym, d, note in items:
            if abs(d.year + d.month / 12 - med) <= 0.75:   # drop typos far from the column's season
                found[(sym, d)] = (note, 'excel')
    # latest season from the 'RESULT ' sheet (A=symbol, C=board meeting date; F/G=lookup)
    res = read_rows(z, sheet_path(z, 'RESULT '), 3000, 8)
    for r in res.values():
        for sc, dc in ((1, 3), (6, 7)):
            s, d = r.get(sc), r.get(dc)
            if s and d and re.fullmatch(r'\d+(\.0+)?', str(d)) and float(d) > 40000:
                found.setdefault((s.strip().upper(), excel_date(d)), ('', 'excel'))
    # drop duplicates within 20 days (same quarter typed twice) keeping the first
    out, last = [], {}
    for (sym, d), (note, src) in sorted(found.items()):
        if sym in last and (d - last[sym]).days < 20:
            continue
        last[sym] = d
        out.append([sym, d.isoformat(), note, src])
    with open(os.path.join(ROOT, 'data', 'result_history.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'date', 'note', 'source'])
        w.writerows(out)
    print('results', len(out), 'symbols', len({o[0] for o in out}))


if __name__ == '__main__':
    main(sys.argv[1])
