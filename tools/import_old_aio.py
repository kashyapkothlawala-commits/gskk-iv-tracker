"""Import the old 'AIO DATA' Excel (2019 onwards): closing VOL, monthly ATM JODI and daily movement.

Usage: python tools/import_old_aio.py "OLD AIO DATA 2019 TO 2024.xlsx"
Sheets read (values only, the formulas are not needed):
  VOLL   - closing IV per script (row 2 = dates from column M, column D = script)
  JODI   - monthly ATM straddle (CE + PE) / price per script (row 1 = dates from column C, column A = script)
  Sheet2 - daily movement % per script (row 2 = dates from column D, column A = script)
Writes docs/data/old/vol.json, jodi.json, move.json: {"SCRIPT": {"YYYY-MM-DD": value}}
(JODI is saved as a %, i.e. x 100). These files are then kept in private storage and never rebuilt.
"""
import datetime as dt, json, os, re, sys, zipfile
from xml.etree.ElementTree import iterparse

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'docs', 'data', 'old')
# name: (sheet name, header row, first date column, script column, first data row, multiplier)
SPEC = {'vol': ('VOLL', 2, 13, 4, 3, 1), 'jodi': ('JODI', 1, 3, 1, 3, 100), 'move': ('Sheet2', 2, 4, 1, 4, 1)}
ALIAS = {'INDIA VIX': 'INDIAVIX', 'VIX': 'INDIAVIX'}


def col_index(ref):
    n = 0
    for ch in re.match(r'[A-Z]+', ref).group():
        n = n * 26 + ord(ch) - 64
    return n


def sheet_path(z, name):
    wb = z.read('xl/workbook.xml').decode()
    rels = z.read('xl/_rels/workbook.xml.rels').decode()
    rid = re.search(r'<sheet name="%s"[^>]*r:id="(rId\d+)"' % re.escape(name), wb).group(1)
    target = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or re.search(r'Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    return 'xl/' + target.group(1).lstrip('/').replace('xl/', '', 1)


def shared_strings(z):
    ss = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for _, el in iterparse(z.open('xl/sharedStrings.xml')):
            if el.tag == NS + 'si':
                ss.append(''.join(t.text or '' for t in el.iter(NS + 't')))
                el.clear()
    return ss


def read_rows(z, path, ss):
    rows = {}
    for _, el in iterparse(z.open(path)):
        if el.tag == NS + 'row':
            cells = {}
            for c in el.findall(NS + 'c'):
                v = c.find(NS + 'v')
                if v is None or v.text is None or c.get('t') in ('e', 'str'):
                    continue
                cells[col_index(c.get('r'))] = ss[int(v.text)] if c.get('t') == 's' else v.text
            rows[int(el.get('r'))] = cells
            el.clear()
    return rows


def main(xlsx):
    z = zipfile.ZipFile(xlsx)
    ss = shared_strings(z)
    os.makedirs(OUT, exist_ok=True)
    for key, (sheet, hr, c0, sc, r0, mult) in SPEC.items():
        rows = read_rows(z, sheet_path(z, sheet), ss)
        head = rows.get(hr, {})
        cols = {}
        for k, v in head.items():
            if k >= c0 and re.fullmatch(r'\d+(\.0+)?', v):
                d = dt.date(1899, 12, 30) + dt.timedelta(days=int(float(v)))
                if 2015 <= d.year <= 2030:
                    cols[k] = d.isoformat()
        out, n = {}, 0
        for r in sorted(rows):
            if r < r0 or sc not in rows[r]:
                continue
            sym = rows[r][sc].strip().upper()
            sym = ALIAS.get(sym, sym)
            if not sym or sym in out:
                continue
            vals = {}
            for k, d in cols.items():
                try:
                    x = float(rows[r].get(k))
                except (TypeError, ValueError):
                    continue
                if x > 0:
                    vals[d] = round(x * mult, 2)
            if vals:
                out[sym] = dict(sorted(vals.items()))
                n += len(vals)
        with open(os.path.join(OUT, key + '.json'), 'w') as f:
            json.dump(out, f, separators=(',', ':'))
        days = sorted({d for v in out.values() for d in v})
        print('%s: %d scripts, %d values, %s to %s' % (key, len(out), n, days[0] if days else '-', days[-1] if days else '-'))


if __name__ == '__main__':
    main(sys.argv[1])
