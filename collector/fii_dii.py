"""FII / DII activity: what foreign funds, domestic funds, broker desks (Pro) and other clients hold in NSE F&O.

Sources (NSE, end of day):
  positions  fao_participant_oi_DDMMYYYY.csv: long / short contracts of the 4 groups in 6 segments.
             NSE keeps the old files, so the first run fetches two years and later runs only what is missing.
  cash       api/fiidiiTradeReact: FII and DII buy / sell in the cash market, ₹ Cr, provisional.
             NSE gives only the latest day here, so this history starts with the first run and is never thrown away.
Writes docs/data/fii.json  {"upd", "cols", "days": [[date, F[12], D[12], P[12], C[12]], ...],
                            "cash": {date: [fii buy, fii sell, dii buy, dii sell]}, "off": [weekdays without a file]}
Env: SUPABASE_URL, SUPABASE_SECRET_KEY (without them only the local file is used), DAYS, DRY_RUN.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NAME = 'fii.json'
PATH = os.path.join(store.LOCAL, NAME)
OI = 'https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_%s.csv'
CASH = 'https://www.nseindia.com/api/fiidiiTradeReact'
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
      'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9', 'Referer': 'https://www.nseindia.com/reports/fii-dii'}
COLS = ['Future Index Long', 'Future Index Short', 'Future Stock Long', 'Future Stock Short',
        'Option Index Call Long', 'Option Index Call Short', 'Option Index Put Long', 'Option Index Put Short',
        'Option Stock Call Long', 'Option Stock Call Short', 'Option Stock Put Long', 'Option Stock Put Short']
WHO = ['FII', 'DII', 'PRO', 'CLIENT']


def num(v):
    v = (v or '').replace(',', '').strip()
    return 0 if v in ('', 'NA', '-') else int(round(float(v)))


def parse_oi(text, day):
    """[F, D, P, C], 12 numbers each. Columns are found by name; None when the file is not what we expect."""
    key = lambda s: re.sub(r'[^a-z]', '', s.lower())
    rows = list(csv.reader(io.StringIO(text)))
    top = next((i for i, r in enumerate(rows) if r and key(r[0]) == 'clienttype'), None)
    if top is None:
        return None
    # the title carries the date: never store one day's file under another day
    title = ' '.join(' '.join(r) for r in rows[:top]).lower()
    months = re.findall(r'jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec', title)
    if months and (day.strftime('%b').lower() not in months or not re.search(r'(?<!\d)0?%d(?!\d)' % day.day, title)):
        print('positions: the file of', day, 'has another date in its title')
        return None
    head = [key(h) for h in rows[top]]
    try:
        at = [head.index(key(c)) for c in COLS]
        got = {r[0].strip().upper(): [num(r[i]) for i in at] for r in rows[top + 1:] if len(r) > max(at)}
        out = [got[w] for w in WHO]
    except (ValueError, KeyError):
        return None
    # every contract has a buyer and a seller: the four groups together must match (small rounding is fine)
    for i in range(0, 12, 2):
        lo, sh = sum(p[i] for p in out), sum(p[i + 1] for p in out)
        if abs(lo - sh) > max(10, 0.001 * max(lo, sh)):
            print('positions', day, 'do not balance in', COLS[i], lo, sh)
            return None
    return out


def parse_cash(rows):
    """(date, [fii buy, fii sell, dii buy, dii sell]) or None"""
    got = {}
    for r in rows if isinstance(rows, list) else []:
        cat = str(r.get('category', '')).upper()
        who = 'F' if 'FII' in cat or 'FPI' in cat else 'D' if 'DII' in cat else None
        if who:
            day = dt.datetime.strptime(r['date'].strip(), '%d-%b-%Y').date().isoformat()
            got[who] = (day, [round(float(str(r[k]).replace(',', '')), 2) for k in ('buyValue', 'sellValue')])
    if len(got) != 2 or got['F'][0] != got['D'][0]:
        return None
    return got['F'][0], got['F'][1] + got['D'][1]


class Nse:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.home()

    def home(self):
        try:
            self.s.get('https://www.nseindia.com/', timeout=30)
        except requests.RequestException:
            pass

    def get(self, url):
        """(status, response); status 0 = no answer"""
        code = 0
        for i in range(3):
            try:
                r = self.s.get(url, timeout=30)
                code = r.status_code
                if code in (200, 404):
                    return code, r
            except requests.RequestException:
                code = 0
            time.sleep(3 * (i + 1))
            self.home()
        return code, None


def load():
    """the saved file. The cash history cannot be fetched again, so a file that exists but cannot be read stops the run."""
    b = store.client()
    if b:
        if any(f['name'] == NAME for f in store.retry(lambda: b.list('', {'limit': 1000, 'search': NAME}))):
            return json.loads(store.retry(b.download, NAME))
    elif os.path.exists(PATH):
        with open(PATH) as f:
            return json.load(f)
    return {'days': [], 'cash': {}, 'off': []}


def update(d, nse, now, span):
    """add the missing days; returns (new position days, new cash day?, days that failed)"""
    today = now.date()
    have, off = {x[0] for x in d['days']}, set(d['off'])
    want = [today - dt.timedelta(days=i) for i in range(span)]
    want = [x for x in want if x.weekday() < 5 and x.isoformat() not in have and x.isoformat() not in off]
    new, bad, row = 0, [], 0
    for day in want:
        code, r = nse.get(OI % day.strftime('%d%m%Y'))
        got = parse_oi(r.content.decode('utf-8', 'replace'), day) if code == 200 else None
        if got:
            d['days'].append([day.isoformat()] + got)
            new += 1
            row = 0
        elif code == 404:
            # a holiday, or today's file is not out yet: only an old day is written off for good
            if (today - day).days > 7:
                off.add(day.isoformat())
        else:
            bad.append(day.isoformat())
            row += 1
            if row >= 5:      # NSE is not answering: stop, the next run continues from here
                break
        time.sleep(0.3)
    d['days'].sort()
    d['off'] = sorted(off)
    cash = None
    code, r = nse.get(CASH)
    if code == 200:
        try:
            cash = parse_cash(r.json())
        except (ValueError, KeyError, TypeError) as e:
            print('cash: unexpected answer', type(e).__name__)
    if cash:
        d['cash'][cash[0]] = cash[1]     # a later run replaces the provisional numbers of the same day
    return new, cash, bad


def main():
    now = dt.datetime.now(IST)
    d = load()
    new, cash, bad = update(d, Nse(), now, int(os.environ.get('DAYS') or 730))
    d.update(upd=now.strftime('%Y-%m-%d %H:%M'), cols=COLS)
    print('FII/DII: %d new position days, %d saved, last %s | cash %s, %d days saved | failed: %s' % (
        new, len(d['days']), d['days'][-1][0] if d['days'] else '-', cash[0] if cash else 'not available', len(d['cash']), bad or 'none'))
    if os.environ.get('DRY_RUN'):
        print(json.dumps(d['days'][-1:]), cash)
    elif new or cash:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH, 'w') as f:
            json.dump(d, f, separators=(',', ':'))
        if store.client():
            store.put([NAME])
    if bad and not new and not cash:
        sys.exit('NSE did not answer')


if __name__ == '__main__':
    main()
