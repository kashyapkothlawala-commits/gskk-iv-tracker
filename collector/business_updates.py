"""Business updates that come before the full result: which NSE filing is one, and the list of all of them.

Many companies publish a few numbers in the first days of a quarter (January, April, July, October): sales, loans and
deposits, production, bookings. Auto makers, brokers, ports and miners do it every month. No exchange has a calendar for
these, and the companies do not announce the day before, so the next day can only be expected from the past ones.

data/business_updates.csv (symbol,date,time,type) = the first such filing of a script in a month, from NSE's corporate
announcements since 2015. type: see TYPES. results_live.py adds new ones within minutes. A wrong line can be
deleted or typed by hand.
build_decay.py, strategy_calls.py and build_updates.py all take their list from this file.

  python collector/business_updates.py 2026-12-01     reads NSE again from this day (without a day: the last 12 days)
"""
import bisect
import csv
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, 'data', 'business_updates.csv')
QUARTER = (1, 4, 7, 10)
LAST_DAY = 12                       # later in the month it is usually the result itself

TYPES = {'auto': 'monthly vehicle sales', 'sales': 'sales update', 'bank': 'loans and deposits', 'prod': 'production and sales volume',
         'client': 'client numbers', 'book': 'property bookings', 'cargo': 'cargo volume', 'oper': 'operational update'}
AUTO = {'MARUTI', 'M&M', 'TMPV', 'TMCV', 'BAJAJ-AUTO', 'HEROMOTOCO', 'TVSMOTOR', 'EICHERMOT', 'ASHOKLEY', 'HYUNDAI', 'ESCORTS', 'FORCEMOT'}
MONTHLY = AUTO | {'ANGELONE', 'ADANIPORTS', 'COALINDIA', 'NMDC', 'JSWSTEEL'}
KIND = {'ANGELONE': 'client', 'ADANIPORTS': 'cargo', 'CONCOR': 'cargo', 'LODHA': 'book', 'PRESTIGE': 'book', 'GODREJPROP': 'book', 'OBEROIRLTY': 'book',
        'DLF': 'book', 'PHOENIXLTD': 'sales', 'ADANIGREEN': 'oper', 'ADANIENSOL': 'oper', 'NAUKRI': 'sales', 'PAYTM': 'oper',
        **{s: 'prod' for s in ('COALINDIA', 'NMDC', 'JSWSTEEL', 'TATASTEEL', 'HINDZINC', 'VEDL', 'APLAPOLLO', 'ULTRACEMCO', 'JINDALSTEL', 'SAIL')},
        **{s: 'sales' for s in ('TRENT', 'TITAN', 'KALYANKJIL', 'DMART', 'GODREJCP', 'DABUR', 'MARICO', 'JUBLFOOD', 'NYKAA', 'ICICILIFE')},
        **{s: 'bank' for s in ('LTF', 'BAJFINANCE', 'RECLTD', 'PFC', 'BANKBARODA', 'BANKINDIA', 'INDIANB', 'INDUSINDBK', 'KARURVYSYA', 'CANBK')}}

# words of the filing, or of its file name (many banks only write "Intimation under SEBI ... Regulations" in the text)
WORDS = re.compile(
    r'quarterly\W+(business |operational |performance |sales |revenue )*update|quarter(ly)? .{0,20}preview|\bupdate\W+(for|on|at|q)\W*(the )?(q[1-4]|quarter|end of|quarterly|operating performance|performance)|'
    r'\bq[1-4]\W*(fy)?\W*\d*\W*(business |sales |quarterly )?update|update\W+q[1-4]\b|\bq[1-4]\W+update|company update .{0,20}quarter|[1-4]q\W?fy\W?\d+.{0,20}update|'
    r'(operating|operational|sales|trading|performance|business) (performance |and demand )?update|update on .{0,20}(performance|demand)|updates? on (the )?(sales volume|operating)|'
    r'operations? updates?|key (business|operational) (update|number)|provisional .{0,40}(figure|number|business|update|financial|parameter|data)|figures.{0,20}\(?provisional|'
    r'unaudited financial figures|(regulation,? 2015,? read with|schedule a of regulation 8 of sebi \().{0,12}prohibition|business performance of the company|company\W*s? business update|monthly business update|'
    r'production (release|and off-?take|performance)|(crude steel|steel).{0,40}(production|deliver|volume)|production and delivery|details of production|sales volume|physical volume|'
    r'(gross |sales |pre-?sales )bookings? (of|value|worth|at)|cargo (volume|handl)|handles? .{0,30}(mmt|cargo)', re.I)
NAMES = re.compile(r'provis|prov_fig|initial_?(financial|final)?_?discl|initialfinancial|pre_?-?(result|earn|business)|key_?-?num|quarterly_?-?up|financial_?update|business_?up|'
                   r'(?<![a-z])pv_?(sep|dec|mar|jun|\d)|q[1-4]_?(fy\d*)?_?(update|preview)|prodn_?sales|^_q[1-4]\.pdf$|finance_?(q[1-4]|signed)|sebilodrq[1-4]|kmblfupdate', re.I)
NOISE = re.compile(r'financial results|results? for the|\baudited|earnings (call|conf)|conference|investor meet|analyst|record date|dividend|\besg\b|annual report|brsr|responsibility|postal|appoint|resign|'
                   r'cessation|certificate|redemption|commercial paper|reconciliation|governance|shareholding|complaint|credit rating|allot|debenture|debt securit|trading window|book closure|'
                   r'clarification|scrutini|general meeting|\bagm\b|tax ded|deduction of tax|transcript|audio|recording|newspaper|litigation|penalt|related party|sustainab|interest rate|mclr|'
                   r'lending rate|e-?auction|bidder|\bmou\b|corrigendum|annexure to|revis|acquisition|merger|work order|orders? worth|secures|esop|stock option', re.I)
SALES = re.compile(r'sales|monthly business update|press release being issued|titled "?press release|copy of (the )?press release|\b(two|three|four) press releases|\bsells [\d.,]+ (lakh )?units|titled "(january|february|march|april|may|june|july|august|september|october|november|december) 20\d\d"|total month|production volume|wholesale|auto volume|report for the month', re.I)
# a few publish on the last days of the quarter itself (CUPID on 31-12-2026): only a title that says so
EARLY = re.compile(r'\bq[1-4]\W*(fy)?\W*\d*\W*(business|operational|sales|quarterly) updates?|quarterly (business |operational |sales )?update', re.I)
# APLAPOLLO on 01-01-2027: titled "Q3FY27 Performance"
TITLE = re.compile(r'\bq[1-4]\W*(fy)?\W*\d*\W*(sales )?performance', re.I)
SKIP = ('Outcome of Board Meeting', 'Investor Presentation', 'Shareholders meeting', 'Credit Rating', 'Record Date', 'Dividend', 'Change in Management', 'Appointment')
BANKS = re.compile(r'BANK$|BNK$|^SBIN$|^PNB$|FIRSTB$|SFB$')


def classify(sym, day, desc, text, file=''):
    """type of the update, or None. day = date of the filing"""
    desc, text, name = desc or '', text or '', re.sub(r'^.*?_\d{8,14}_', '_', os.path.basename(file or ''))
    if desc.startswith(SKIP) or NOISE.search(text):
        return None
    if day.day >= 28 and day.month + 1 in (4, 7, 10, 13) and sym not in MONTHLY and EARLY.search(text):
        return KIND.get(sym) or ('bank' if BANKS.search(sym) else 'oper')
    if day.day > LAST_DAY:
        return None
    if sym in AUTO:
        if sym in ('TMPV', 'TMCV') and re.search(r'jaguar|jlr', text, re.I):
            return 'sales' if day.month in QUARTER and re.search(r'sales|wholesale|volume', text, re.I) else None
        return 'auto' if day.day <= 5 and SALES.search(text) and not re.search(r'milestone|crosse[sd]|launch', text, re.I) else None
    if day.month not in QUARTER and sym not in MONTHLY:
        return None
    if sym == 'GODREJPROP':          # the title rarely says more than "Press Release"
        return 'book' if day.day >= 5 and desc == 'Press Release' and re.search(r'press release"|quarter|booking', text, re.I) else None
    if not (WORDS.search(text) or NAMES.search(name) or desc == 'Monthly Business Updates' or KIND.get(sym) == 'prod' and TITLE.search(text)):
        return None
    return KIND.get(sym) or ('bank' if BANKS.search(sym) else 'oper')


# ---------------------------------------------------------------- when is the next one?

LOOK, NEED = 6, 3                   # the last six quarters decide the usual days; fewer than three are no pattern
BUY = 'sales'                       # the only kind where buying options before the update paid in our test


def reaction(t, tdays):
    """index in tdays (ISO, sorted) of the first session that knows a filing of time t; the close is 15:30"""
    i = bisect.bisect_left(tdays, t.date().isoformat())
    return i + (i < len(tdays) and tdays[i] == t.date().isoformat() and t.strftime('%H:%M') >= '15:30')


def active(times, today, monthly=False):
    """still a habit: at least 3 of the last 8 quarters (or months), or the last one"""
    step = 1 if monthly else 3
    m0 = today.year * 12 + today.month - 1
    if not monthly:
        m0 -= m0 % 3
    ago = {(m0 - (t.year * 12 + t.month - 1)) // step for t in times if monthly or t.month in QUARTER}
    return len(ago & set(range(9))) >= NEED or bool(ago & ({0, 1} if today.day <= LAST_DAY else {0}))


def expect(times, month, tdays):
    """when the update of this month ('2027-01') should move the price, from the last six quarters:
    {'first', 'usual', 'last', 'eve'} as trading days; eve = the last close before the first of them. None = too few to say"""
    def start(m):
        return bisect.bisect_left(tdays, m + '-01')
    past = [t for t in times if t.strftime('%Y-%m') < month and t.strftime('%Y-%m-%d') > tdays[0]][-LOOK:]
    n = sorted(reaction(t, tdays) - start(t.strftime('%Y-%m')) for t in past)
    a = start(month)
    if len(n) < NEED or a < 1 or a + n[-1] >= len(tdays):
        return None
    return {'first': tdays[a + n[0]], 'usual': tdays[a + n[len(n) // 2]], 'last': tdays[a + n[-1]], 'eve': tdays[a + n[0] - 1]}


def next_month(times, today, monthly):
    """month of the next update: this month while it is still open, else the next quarter (or month)"""
    y, m = today.year, today.month
    out = any((t.year, t.month) == (y, m) for t in times)
    if out or today.day > LAST_DAY or not (monthly or m in QUARTER):
        m += 1
        while not monthly and (m - 1) % 12 + 1 not in QUARTER:
            m += 1
        y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return '%d-%02d' % (y, m)


def is_monthly(s, k):
    return s in MONTHLY and k != BUY


def quarterly(today):
    """{symbol: (earliest usual day of the month, what)} of the stocks with an update after each quarter; those with numbers every month are left out"""
    out = {}
    for (s, k), v in load().items():
        v = [t for t in v if t.month in QUARTER]
        if v and not is_monthly(s, k) and active(v, today):
            d = min(t.day for t in v[-LOOK:])
            if s not in out or d < out[s][0]:
                out[s] = (d, TYPES[k])
    return out


def to_buy(today, tdays):
    """{symbol: last expected trading day} of the sales updates that can move the price from the next session on (tdays as dates)"""
    days, out = [d.isoformat() for d in tdays], {}
    t = today.isoformat()
    for (s, k), v in load().items():
        v = [x for x in v if x.month in QUARTER]
        if k != BUY or not v or not active(v, today):
            continue
        for m in {next_month(v, today, False), next_month(v, today + dt.timedelta(5), False)}:
            e = expect(v, m, days)
            if e and e['eve'] == t and not any(x.strftime('%Y-%m') == m for x in v):
                out[s] = e['last']
    return out


# ---------------------------------------------------------------- the list

def load():
    """{(symbol, type): [datetime, ...]} oldest first"""
    out = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            for r in csv.DictReader(f):
                out.setdefault((r['symbol'], r['type']), []).append(dt.datetime.fromisoformat(r['date'] + ' ' + (r['time'] or '00:00')))
    return {k: sorted(v) for k, v in out.items()}


def add(rows):
    """rows = [(symbol, datetime, type)]: the first filing of a month counts. Returns the new ones and saves the file"""
    have, new = load(), []
    for s, t, k in sorted(rows, key=lambda r: r[1]):
        old = have.setdefault((s, k), [])
        if not any((x.year, x.month) == (t.year, t.month) for x in old):
            old.append(t)
            new.append((s, t, k))
    if new:
        with open(FILE, 'w', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['symbol', 'date', 'time', 'type'])
            w.writerows([s, t.date().isoformat(), t.strftime('%H:%M'), k] for (s, k), v in sorted(have.items()) for t in sorted(v))
    return new


def pick(rows, fo):
    """updates among NSE's announcement rows: [(symbol, datetime, type)]"""
    out = []
    for x in rows or []:
        s = (x.get('symbol') or '').strip().upper()
        try:
            t = dt.datetime.strptime((x.get('sort_date') or '')[:16], '%Y-%m-%d %H:%M')
        except ValueError:
            continue
        k = classify(s, t.date(), x.get('desc'), x.get('attchmntText'), x.get('attchmntFile')) if s in fo else None
        if k:
            out.append((s, t, k))
    return out


def pick_items(items, fo):
    """the same among the announcements as live_feed.py reads them (NSE and BSE): COALINDIA filed at BSE only on 01-01-2027"""
    out = []
    for x in items or []:
        if x['s'] in fo and x.get('src') in ('NSE', 'BSE'):
            t = dt.datetime.strptime(x['t'][:16], '%Y-%m-%d %H:%M')
            k = classify(x['s'], t.date(), x.get('sub'), x['h'], x.get('u'))
            if k:
                out.append((x['s'], t, k))
    return out


def fetch(first, last, fo):
    """NSE's announcements of all companies, three days at a time"""
    from fetch_results import get, nse_session
    s, out = nse_session(), []
    while first <= last:
        b = min(last, first + dt.timedelta(2))
        out += pick(get(s, 'https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=%s&to_date=%s' % (
            first.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y'))), fo)
        first = b + dt.timedelta(1)
    return out


def main():
    import bse
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    first = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else today - dt.timedelta(12)
    new = add(fetch(first, today, set(bse.fo_names())))
    print('business updates: %d new %s' % (len(new), ', '.join('%s %s' % (s, t.date()) for s, t, _ in new)))


if __name__ == '__main__':
    main()
