"""Read the strike-wise IV of KASHYAP's MCX AIO Excel (a copy without a password) into one file for the MCX Live IV page.

  python tools/import_mcx_excel.py "MCX AIO.xlsx" mcx_excel.json
Sheets NATURAL GAS, CRUDE OIL, SILVER, GOLD, COPPER: one column per reading (date, time, future, days to expiry), the call IV of
every strike in the first block of rows and the put IV in the second. The result {"s": {name: {"day time": [future, days to
expiry, ATM IV, {strike: call IV}, {strike: put IV}]}}} goes in with the button on docs/mcxiv.html (live_mcx.py import_excel()).
Corrected: 705 typed for 70.5, times without a clear AM / PM. Left out: dates that do not fit between their neighbours (day and
month mixed up), weekends. ATM IV = call and put IV at the future price, between the two strikes around it.
The numbers are private: never commit the Excel or the result.
"""
import datetime as dt
import json
import re
import statistics as S
import sys

import openpyxl

# sheet: name, rows (0 = first) of days to expiry, time, price
SHEETS = {'NATURAL GAS': ('NATURALGAS', 1, 3, 4), 'CRUDE OIL': ('CRUDEOIL', 0, 2, 3), 'SILVER': ('SILVER', 0, 2, 3),
          'GOLD': ('GOLD', 0, 2, 3), 'COPPER': ('COPPER', 0, 2, 3)}
num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)


def clock(v):
    """minutes of the day from 23:00, '4.15 PM', '11.25 pm' ..."""
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    m = re.match(r'\s*(\d{1,2})[.:,;]?\s*(\d{2})?\s*([ap])?', str(v or ''), re.I)
    if not m:
        return None
    h, mi, ap = int(m[1]), int(m[2] or 0), (m[3] or '').lower()
    if h > 24 or mi > 59:
        return None
    return (h + 12 if ap == 'p' and h < 12 else 0 if ap == 'a' and h == 12 else h) * 60 + mi


def in_order(ds):
    """the dates that fit in the order of the columns; the others are None (cheapest way over all columns)"""
    best = []
    for i, d in enumerate(ds):
        cost = .4 * (d.weekday() == 5) + (d.weekday() == 6)
        b = (cost + 3 * i, None)
        for j in range(max(0, i - 12), i):
            if ds[j] <= d:
                v = best[j][0] + cost + 3 * (i - j - 1) + min(2, max(0, (d - ds[j]).days - 4) * .05)
                b = min(b, (v, j), key=lambda x: x[0])
        best.append(b)
    out, i = [None] * len(ds), min(range(len(ds)), key=lambda i: best[i][0] + 3 * (len(ds) - 1 - i))
    while i is not None:
        out[i], i = ds[i], best[i][1]
    return out


def clean(cells):
    out = {}
    for i, (k, v) in enumerate(cells):
        nb = [x for _, x in cells[max(0, i - 3):i] + cells[i + 1:i + 4] if 3 < x < 250]
        if nb:
            m = S.median(nb)
            v = next((v / f for f in (1, 10, 100, .1) if .72 * m < v / f < 1.4 * m), None)
        if v and 3 < v < 250:
            out[k] = round(v, 2)
    return out


def at_price(b, p):
    ks = sorted(b)
    lo, hi = [k for k in ks if k <= p], [k for k in ks if k >= p]
    if lo and hi and hi[0] - lo[-1] <= .06 * p:
        a, c = lo[-1], hi[0]
        return b[a] if a == c else b[a] + (b[c] - b[a]) * (p - a) / (c - a)
    k = min(ks, key=lambda k: abs(k - p), default=None)
    return b[k] if k and abs(k - p) <= .03 * p else None


def read(rows, dte_row, time_row, price_row):
    cell = lambda i, c: rows[i][c] if c < len(rows[i]) else None
    blocks, last = [], None
    for i in range(5, len(rows)):
        k = cell(i, 0) if rows[i] else None
        if num(k):
            if last is None or k < last:
                blocks.append([])
            blocks[-1].append((i, k))
            last = k
    cols = []
    for c in range(1, max(map(len, rows))):
        ds = [x.date() for x in (cell(i, c) for i in range(5)) if isinstance(x, dt.datetime) and 2021 < x.year < 2028]
        if ds:
            cols.append((c, ds[-1]))
    price = [cell(price_row, c) for c, _ in cols]
    price = [p if num(p) and p > 0 else None for p in price]
    out, prev = {}, None
    for i, ((c, _), d) in enumerate(zip(cols, in_order([d for _, d in cols]))):
        nb = [p for p in price[max(0, i - 4):i] + price[i + 1:i + 5] if p]
        p = price[i]
        if not d or d.weekday() > 4 or not p or nb and not .75 * S.median(nb) < p < 1.33 * S.median(nb):
            continue
        ce, pe = (clean([(k, float(cell(r, c))) for r, k in b if num(cell(r, c)) and 3 < cell(r, c)]) for b in (blocks + [[], []])[:2])
        if not ce and not pe:
            continue
        a = [x for x in (at_price(ce, p), at_price(pe, p)) if x]
        iv = round(S.mean(a), 2) if a and max(a) <= 1.35 * min(a) else None
        t = clock(cell(time_row, c))
        t = (990 if prev != d else 1405) if t is None else 1405 if t < 540 else t
        prev, left = d, cell(dte_row, c)
        while '%s %02d:%02d' % (d, t // 60, t % 60) in out:
            t += 1
        out['%s %02d:%02d' % (d, t // 60, t % 60)] = [p, int(left) if num(left) and 0 <= left < 120 else None, iv,
                                                    {'%g' % k if k < 1e5 else str(int(k)): v for k, v in ce.items()},
                                                    {'%g' % k if k < 1e5 else str(int(k)): v for k, v in pe.items()}]
    good = [r for r in out.values() if r[2]]
    ivs = [r[2] for r in good]
    for i, r in enumerate(good):                    # a value far from the readings around it is a slip
        nb = ivs[max(0, i - 4):i] + ivs[i + 1:i + 5]
        if nb and not .6 * S.median(nb) < ivs[i] < 1.7 * S.median(nb):
            r[2] = None
    return out


if __name__ == '__main__':
    wb = openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True)
    res = {name: read([list(r) for r in wb[sh].iter_rows(values_only=True)], *pos) for sh, (name, *pos) in SHEETS.items() if sh in wb.sheetnames}
    with open(sys.argv[2], 'w') as f:
        json.dump({'v': 1, 's': res}, f, separators=(',', ':'))
    print({n: (len(v), min(v)[:10], max(v)[:10]) for n, v in res.items()})
