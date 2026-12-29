"""When was each result date announced (board meeting intimation)?

data/result_announced.csv (symbol,result_date,announced,source) is used by the Result IV dashboard:
IV of a script is shown from the day its result date was announced to 5 trading days after the result.
  source nse  = time stamp of the NSE board meeting intimation (fetch_results.py, also old results)
  source live = first time the live result watch saw the date on NSE / BSE (results_live.py)
The earliest known day wins. A row can be typed by hand (source manual) to fix a wrong day.
"""
import csv, datetime as dt, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, 'data', 'result_announced.csv')
COLS = ['symbol', 'result_date', 'announced', 'source']


def load():
    """{(symbol, result_date iso): (announced iso, source)}"""
    out = {}
    if os.path.exists(PATH):
        with open(PATH) as f:
            for r in csv.DictReader(f):
                try:
                    dt.date.fromisoformat(r['result_date'])
                    dt.date.fromisoformat(r['announced'])
                except (ValueError, KeyError, TypeError):
                    continue
                out[(r['symbol'].strip().upper(), r['result_date'])] = (r['announced'], (r.get('source') or '').strip())
    return out


def merge(rows):
    """rows: [(symbol, result_date, announced, source)] (dates as date or iso). Keeps the earliest
    announced day (a manual row is never replaced). Returns how many rows were added or changed."""
    have = load()
    n = 0
    for sym, rd, an, src in rows:
        rd, an = str(rd)[:10], str(an)[:10]
        if an > rd:                      # a filing after the meeting is not the intimation
            continue
        k = (sym.strip().upper(), rd)
        old = have.get(k)
        if old and (old[1] == 'manual' or old[0] <= an):
            continue
        have[k] = (an, src)
        n += 1
    if n:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(COLS)
            for (sym, rd), (an, src) in sorted(have.items()):
                w.writerow([sym, rd, an, src])
    return n
