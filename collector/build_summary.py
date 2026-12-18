"""Build docs/data/latest.json (the main table of the website) from the per-script files."""
import csv, datetime as dt, glob, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WINDOW = 90          # same as the Excel: last 90 entries of the 9:30 / 3:25 readings
EXCEL_SLOTS = ('09:30', '15:25')


def read_csv(name):
    path = os.path.join(ROOT, 'data', name)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return {r['symbol']: r for r in csv.DictReader(f)}


def main():
    today = dt.datetime.now(IST).date()
    results, moves, sectors = read_csv('results.csv'), read_csv('moves.csv'), read_csv('sectors.csv')
    rows, last_ts = [], ''
    for path in sorted(glob.glob(os.path.join(ROOT, 'docs', 'data', 'sym', '*.json'))):
        with open(path) as f:
            d = json.load(f)
        iv = d['iv']
        if not iv:
            continue
        sym = d['symbol']
        last_day = iv[-1][0][:10]
        if (today - dt.date.fromisoformat(last_day)).days > 30:
            continue  # no longer in F&O
        last_ts = max(last_ts, iv[-1][0])
        base = [v for t, v in iv if t[11:] in EXCEL_SLOTS][-WINDOW:]
        day = {t[11:]: v for t, v in iv if t[:10] == last_day}
        prev_days = sorted({t[:10] for t, _ in iv if t[:10] < last_day})
        prev_close = None
        if prev_days:
            pv = [v for t, v in iv if t[:10] == prev_days[-1]]
            prev_close = pv[-1]
        nx = [v for t, v in d.get('nx', []) if t[:10] == last_day]
        res = (results.get(sym) or {}).get('result_date') or ''
        dor = (dt.date.fromisoformat(res) - today).days if res else None
        m = moves.get(sym) or {}
        rows.append({
            's': sym, 'sec': (sectors.get(sym) or {}).get('sector', ''),
            'iv': iv[-1][1], 'nx': nx[-1] if nx else None, 't': iv[-1][0], 'day': day, 'prev': prev_close,
            'min': min(base) if base else None, 'avg': round(sum(base) / len(base), 2) if base else None,
            'max': max(base) if base else None, 'n': len(iv),
            'res': res, 'dor': dor,
            'mv': [m.get('move_2', ''), m.get('move_5', ''), m.get('move_10', ''), m.get('move_120', '')],
        })
    out = {'updated': last_ts, 'rows': rows}
    with open(os.path.join(ROOT, 'docs', 'data', 'latest.json'), 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    print('summary rows', len(rows), 'last', last_ts)


if __name__ == '__main__':
    main()
