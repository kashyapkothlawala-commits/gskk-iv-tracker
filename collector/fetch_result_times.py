"""Result announcement TIME (not only the date) for every F&O script, for the gap scanner.

The gap scanner (Results page) needs to know if a result came after market close (or before the
next open), so the next-day gap can be measured from the last close before the result.

Writes data/result_times.csv (symbol,time,source), time = 'YYYY-MM-DD HH:MM' IST of the first
filing of that result on NSE or BSE. Filings of one result within 4 days are kept as one row (the earliest).
  - daily run: fetch_results_bse.py adds the BSE filings of the last 15 days (add_times below)
  - live watch: results_live.py keeps the time in data/results_live.csv
  - this script: one-time history from NSE, per script: corporate announcements (the result itself,
    real time) and the financial-results XBRL filing (often hours later, used only where no
    announcement is found). Runs by itself while the file is small, or with BACKFILL=1.
"""
import csv, datetime as dt, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bse  # noqa: E402

OUT = os.path.join(bse.ROOT, 'data', 'result_times.csv')
START = dt.date(2015, 1, 1)
CLUSTER_DAYS = 4
BUDGET = int(os.environ.get('TIMES_BUDGET_SEC') or 40 * 60)   # per step; a later run fills the rest
NOISE = ('intimation', 'clarification', 'sought', 'newspaper', 'trading window', 'analyst', 'investor meet',
         'earnings call', 'con. call', 'conference call', 'record date', 'dividend', 'postal ballot')


def load():
    out = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            for r in csv.DictReader(f):
                try:
                    t = dt.datetime.strptime(r['time'][:16], '%Y-%m-%d %H:%M')
                except (ValueError, TypeError):
                    continue
                out.setdefault(r['symbol'], []).append((t, r.get('source') or ''))
    return out


def merge(have, sym, t, src):
    """add one filing time; a filing within CLUSTER_DAYS of a known one is the same result (keep the earliest)"""
    lst = have.setdefault(sym, [])
    for i, (u, s) in enumerate(lst):
        if abs((t - u).total_seconds()) < CLUSTER_DAYS * 86400:
            srcs = sorted(set(filter(None, s.split('+'))) | {src})
            lst[i] = (min(t, u), '+'.join(srcs))
            return
    lst.append((t, src))


def save(have):
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'time', 'source'])
        for sym in sorted(have):
            for t, src in sorted(have[sym]):
                w.writerow([sym, t.strftime('%Y-%m-%d %H:%M'), src])


def add_times(rows):
    """rows = [(symbol, datetime, 'NSE'|'BSE')] -> merged into data/result_times.csv"""
    have = load()
    for sym, t, src in rows:
        if t and t.hour + t.minute:        # a date without a time is no use here
            merge(have, sym, t.replace(second=0, microsecond=0), src)
    save(have)


def ptime(v):
    v = (v or '').strip()
    for fmt, n in (('%d-%b-%Y %H:%M:%S', 20), ('%d-%b-%Y %H:%M', 17), ('%Y-%m-%d %H:%M:%S', 19), ('%Y-%m-%dT%H:%M:%S', 19),
                   ('%d-%m-%Y %H:%M:%S', 19), ('%d %b %Y %H:%M:%S', 20)):
        try:
            return dt.datetime.strptime(v[:n], fmt)
        except ValueError:
            pass
    return None


def nse_history(fo):
    """NSE financial results filed per script, with the time they were disseminated"""
    from fetch_results import nse_session
    out = []
    s = nse_session()
    t0 = time.time()
    for i, sym in enumerate(sorted(fo)):
        if time.time() - t0 > BUDGET:
            print('nse: time budget used up at %s (%d of %d scripts)' % (sym, i, len(fo)))
            break
        if i and i % 40 == 0:
            s = nse_session()          # fresh cookies now and then
        rows = []
        for period in ('Quarterly', 'Annual'):
            url = 'https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol=%s&period=%s' % (sym.replace('&', '%26'), period)
            try:
                r = s.get(url, timeout=40)
                if r.status_code == 200 and r.text.strip()[:1] in '[{':
                    j = r.json()
                    rows += j if isinstance(j, list) else (j.get('data') or [])
            except Exception as e:  # noqa: BLE001
                print('nse', sym, type(e).__name__)
            time.sleep(0.8)
        n = 0
        for x in rows:
            t = ptime(x.get('broadCastDate') or x.get('exchdisstime') or x.get('filingDate') or '')
            if t and t.date() >= START:
                out.append((sym, t, 'NSE'))
                n += 1
        if i < 3 or not n:
            print('nse %s: %d filings' % (sym, n))
    return out


def nse_announcements(fo):
    """NSE corporate announcements per script (the result PDF / outcome of board meeting), with the time
    NSE put it out. This is the real announcement time; the financial-results (XBRL) filing is often hours later."""
    from fetch_results import nse_session
    from results_live import is_result_filing
    out = []
    s = nse_session()
    today = dt.date.today()
    t0 = time.time()
    for i, sym in enumerate(sorted(fo)):
        if time.time() - t0 > BUDGET:
            print('nse ann: time budget used up at %s (%d of %d scripts)' % (sym, i, len(fo)))
            break
        if i and i % 30 == 0:
            s = nse_session()
        n, a = 0, START
        while a <= today:
            b = min(dt.date(a.year + 2, a.month, a.day) - dt.timedelta(days=1), today)
            url = ('https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=%s&from_date=%s&to_date=%s'
                   % (sym.replace('&', '%26'), a.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y')))
            try:
                r = s.get(url, timeout=40)
                rows = r.json() if r.status_code == 200 and r.text.strip()[:1] in '[{' else []
            except Exception as e:  # noqa: BLE001
                print('nse ann', sym, type(e).__name__)
                rows = []
            for x in rows if isinstance(rows, list) else (rows.get('data') or []):
                if is_result_filing(x.get('desc'), x.get('attchmntText')):
                    t = ptime(x.get('an_dt') or x.get('sort_date') or '')
                    if t:
                        out.append((sym, t, 'NSE'))
                        n += 1
            time.sleep(0.5)
            a = b + dt.timedelta(days=1)
        if i < 3 or not n:
            print('nse ann %s: %d result announcements' % (sym, n))
    return out


def main():
    have = load()
    total = sum(len(v) for v in have.values())
    if total >= 3000 and not os.environ.get('BACKFILL'):
        print('result times: %d rows, history already there (BACKFILL=1 to fetch again)' % total)
        return
    fo = set(bse.fo_names())
    # announcements first: the real time. The XBRL filing time (later) only fills results without an announcement.
    jobs = [('NSE announcements', nse_announcements)] + ([('NSE financial results', nse_history)] if total < 3000 else [])
    for name, fn in jobs:
        try:
            got = fn(fo)
            print('%s: %d result filings with time' % (name, len(got)))
            add_times(got)              # saved after each step, so a slow or stopped run keeps what it got
        except Exception as e:  # noqa: BLE001
            print('%s failed: %s' % (name, e))
    have = load()
    print('result times: %d results of %d scripts' % (sum(len(v) for v in have.values()), len(have)))


if __name__ == '__main__':
    main()
