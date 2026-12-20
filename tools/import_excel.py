"""One-time import of the historical IV from the Excel 'VOL DATA' sheet.

Usage: python tools/import_excel.py "KASHYAP MY EXCEL.xlsx"
Writes docs/data/sym/<SYMBOL>.json, data/results.csv and data/moves.csv.
Each Excel date has (usually) 2 columns: the 1st is the 9:30 entry, the 2nd the 3:25 entry.
"""
import csv, datetime, json, os, re, sys, zipfile
from collections import defaultdict
from xml.etree.ElementTree import iterparse

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def col_index(ref):
    n = 0
    for ch in re.match(r'[A-Z]+', ref).group():
        n = n * 26 + ord(ch) - 64
    return n


def excel_date(v):
    return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(v)))


def sheet_path(z, name):
    wb = z.read('xl/workbook.xml').decode()
    rels = z.read('xl/_rels/workbook.xml.rels').decode()
    rid = re.search(r'<sheet name="%s" sheetId="\d+" r:id="(rId\d+)"' % re.escape(name), wb).group(1)
    target = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or \
        re.search(r'Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    return 'xl/' + target.group(1)


def read_rows(z, path, max_row, max_col=None):
    ss = []
    for _, el in iterparse(z.open('xl/sharedStrings.xml')):
        if el.tag == NS + 'si':
            ss.append(''.join(t.text or '' for t in el.iter(NS + 't')))
            el.clear()
    rows = {}
    for _, el in iterparse(z.open(path)):
        if el.tag == NS + 'row':
            r = int(el.get('r'))
            if r <= max_row:
                cells = {}
                for c in el.findall(NS + 'c'):
                    ci = col_index(c.get('r'))
                    if max_col and ci > max_col:
                        continue
                    v = c.find(NS + 'v')
                    if v is None or v.text is None:
                        continue
                    val = v.text
                    if c.get('t') == 's':
                        val = ss[int(val)]
                    cells[ci] = val
                if cells:
                    rows[r] = cells
            el.clear()
    return rows


def num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, 2) if x > 0 else None


def main(xlsx):
    z = zipfile.ZipFile(xlsx)
    rows = read_rows(z, sheet_path(z, 'VOL DATA'), 400)
    header = rows[2]
    date_cols = sorted(k for k in header if k >= 12 and re.fullmatch(r'\d+(\.0+)?', header[k]))
    # assign a time to each column: 1st of a date -> 09:30, last -> 15:25, middle ones -> 12:30
    by_date = defaultdict(list)
    for k in date_cols:
        d = excel_date(header[k])
        if d.year < 2020:
            continue  # typo dates (e.g. 2002) in the sheet
        by_date[d].append(k)
    col_ts = {}
    for d, ks in by_date.items():
        slots = ['09:30'] if len(ks) == 1 else ['09:30'] + ['12:30'] * (len(ks) - 2) + ['15:25']
        if len(ks) > 3:
            slots = ['09:30'] + ['%02d:30' % (10 + i) for i in range(len(ks) - 2)] + ['15:25']
        for k, s in zip(ks, slots):
            col_ts[k] = '%s %s' % (d.isoformat(), s)

    out = os.path.join(ROOT, 'docs', 'data', 'sym')
    os.makedirs(out, exist_ok=True)
    moves = []
    seen = set()
    for r in sorted(rows):
        if r < 3 or 4 not in rows[r]:
            continue
        sym = rows[r][4].strip().upper()
        if sym in seen:
            continue
        seen.add(sym)
        if sym == 'VIX':
            sym = 'INDIAVIX'
        series = []
        for k in date_cols:
            if k in col_ts:
                v = num(rows[r].get(k))
                if v is not None:
                    series.append([col_ts[k], v])
        series.sort()
        with open(os.path.join(out, safe(sym) + '.json'), 'w') as f:
            json.dump({'symbol': sym, 'iv': series}, f, separators=(',', ':'))
        moves.append([sym] + [num(rows[r].get(c)) or '' for c in (5, 6, 7, 8)])

    with open(os.path.join(ROOT, 'data', 'moves.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'move_120', 'move_2', 'move_5', 'move_10'])
        w.writerows(moves)

    # result dates: 'RESULT ' sheet, columns F (symbol) / G (date)
    res = read_rows(z, sheet_path(z, 'RESULT '), 2000, 8)
    with open(os.path.join(ROOT, 'data', 'results.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'result_date'])
        for r in sorted(res):
            s, d = res[r].get(6), res[r].get(7)
            if s and d and re.fullmatch(r'\d+(\.0+)?', d) and int(float(d)) > 36000:   # 0 / empty cell = 1899
                w.writerow([s.strip().upper(), excel_date(d).isoformat()])
    # sectors: 'Sheet1' columns A (symbol) / B (sector)
    sec = read_rows(z, sheet_path(z, 'Sheet1'), 400, 2)
    with open(os.path.join(ROOT, 'data', 'sectors.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'sector'])
        for r in sorted(sec):
            s, g = sec[r].get(1), sec[r].get(2)
            if r > 3 and s and g:
                w.writerow([s.strip().upper(), g.strip().upper()])
    print('symbols', len(seen), 'columns', len(col_ts))


def safe(sym):
    return re.sub(r'[^A-Z0-9_-]', '_', sym)


if __name__ == '__main__':
    main(sys.argv[1])
