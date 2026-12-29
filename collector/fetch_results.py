"""Result (board meeting) dates from NSE: upcoming + past.

Writes data/results_online.csv (symbol,date,purpose). Merged with the Excel history by build_analytics.py.
NSE needs browser-like headers and a cookie from the home page first.
"""
import csv, datetime as dt, os, time
import requests

import announced

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'results_online.csv')
H = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
     'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9',
     'Referer': 'https://www.nseindia.com/companies-listing/corporate-filings-event-calendar'}


def is_result(purpose):
    p = (purpose or '').lower()
    return 'result' in p or 'financial' in p


def nse_session():
    s = requests.Session()
    s.headers.update(H)
    s.get('https://www.nseindia.com/', timeout=30)
    time.sleep(1)
    return s


def get(s, url):
    for i in range(3):
        r = s.get(url, timeout=40)
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                pass
        time.sleep(3)
        s.get('https://www.nseindia.com/', timeout=30)
    print('failed', url, r.status_code)
    return []


def pdate(v):
    for fmt in ('%d-%b-%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try:
            return dt.datetime.strptime(v.strip()[:11], fmt).date()
        except (ValueError, AttributeError):
            pass
    return None


def main():
    s = nse_session()
    found, ann = {}, []
    if os.path.exists(OUT):
        with open(OUT) as f:
            for r in csv.DictReader(f):
                found[(r['symbol'], r['date'])] = r['purpose']
    # upcoming events
    for e in get(s, 'https://www.nseindia.com/api/event-calendar?index=equities') or []:
        d = pdate(e.get('date', ''))
        if d and is_result(e.get('purpose')) :
            found[(e['symbol'].upper(), d.isoformat())] = e.get('purpose', '')
    # past board meetings, quarter by quarter (first run: from 2016; later: last 120 days)
    today = dt.date.today()
    # also once when the announce-day file (Result IV dashboard) is new, so old results get their announce day
    start = dt.date(2008, 1, 1) if not os.path.exists(OUT) or not os.path.exists(announced.PATH) or os.environ.get('BACKFILL') else today - dt.timedelta(days=120)
    a = start
    while a <= today + dt.timedelta(days=60):
        b = a + dt.timedelta(days=89)
        url = ('https://www.nseindia.com/api/corporate-board-meetings?index=equities&from_date=%s&to_date=%s'
               % (a.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y')))
        for e in get(s, url) or []:
            d = pdate(e.get('bm_date', ''))
            if d and is_result(e.get('bm_purpose')):
                found[(e['bm_symbol'].upper(), d.isoformat())] = (e.get('bm_purpose') or '')[:80]
                # when the intimation was filed = the day the result date was announced (Result IV dashboard)
                a_day = pdate(e.get('bm_timestamp') or e.get('bm_timestamp_full') or '')
                if a_day and a_day <= d:
                    ann.append((e['bm_symbol'].upper(), d, a_day, 'nse'))
        time.sleep(1.5)
        a = b + dt.timedelta(days=1)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'date', 'purpose'])
        for (sym, d), p in sorted(found.items()):
            w.writerow([sym, d, p])
    print('online results', len(found), '| announce days added', announced.merge(ann))
    if not found:
        raise SystemExit('NSE gave no data')


if __name__ == '__main__':
    main()
