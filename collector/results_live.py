"""Live result watch (result season: every 10 minutes, see .github/workflows/results-live.yml).

Checks NSE and BSE for F&O companies that
  1) just filed their results (NSE corporate announcements + BSE 'Result' announcements), and
  2) just announced a result date (NSE event calendar + BSE forthcoming results), and
  3) just published a business update before the result: sales, loans, production (business_updates.py; NSE only).
Writes docs/data/result_live.json, which every page of the site reads to show a pop-up,
and sends a Telegram message when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set (GitHub Secrets).
The previous file is kept (Supabase storage or the repo) so nothing is announced twice.
"""
import csv, datetime as dt, html, json, os, sys, time
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bse  # noqa: E402
import announced  # noqa: E402
import business_updates  # noqa: E402
from fetch_results import get as nse_get, is_result, nse_session, pdate as nse_pdate  # noqa: E402

ROOT = bse.ROOT
OUT = os.path.join(ROOT, 'docs', 'data', 'result_live.json')
FOUND = os.path.join(ROOT, 'data', 'results_live.csv')   # results seen by this watch, used by the whole site
DATES = os.path.join(ROOT, 'data', 'results_upcoming.csv')   # result dates NSE / BSE list right now, used by the whole site
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DRY_RUN = bool(os.environ.get('DRY_RUN'))
SEASON = {1, 2, 4, 5, 7, 8, 10, 11}       # months when most quarterly results come
KEEP_DAYS = 3


NOISE = ('intimation', 'clarification', 'sought', 'newspaper', 'trading window',
         'analyst', 'investor meet', 'earnings call', 'con. call', 'conference call')


def is_noise(text):
    """date announcements, exchange clarifications, newspaper ads, calls: not the result itself"""
    t = (text or '').lower()[:200]
    return any(w in t for w in NOISE)


def is_result_filing(desc, text):
    d, t = (desc or '').lower(), (text or '').lower()
    if is_noise(d) or is_noise(t):
        return False
    return 'financial result' in d or ('outcome' in d and 'result' in t)


def nse_part(fo, now):
    """-> (filings [(sym, time, head, url)], future dates {sym: date}, business updates [(sym, time, type)])"""
    filings, dates, ups = [], {}, []
    try:
        s = nse_session()
    except requests.RequestException as e:
        print('nse session failed', e)
        return filings, dates, ups
    a = (now - dt.timedelta(days=1)).strftime('%d-%m-%Y')
    rows = nse_get(s, 'https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=%s&to_date=%s'
                   % (a, now.strftime('%d-%m-%Y'))) or []
    ups = business_updates.pick(rows, fo)
    for x in rows:
        sym = (x.get('symbol') or '').upper()
        if sym not in fo or not is_result_filing(x.get('desc'), x.get('attchmntText')):
            continue
        t = None
        for fmt in ('%d-%b-%Y %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                t = dt.datetime.strptime((x.get('an_dt') or x.get('sort_date') or '').strip(), fmt)
                break
            except ValueError:
                pass
        if t:
            filings.append((sym, t, (x.get('attchmntText') or x.get('desc') or '')[:160], x.get('attchmntFile') or ''))
    for e in nse_get(s, 'https://www.nseindia.com/api/event-calendar?index=equities') or []:
        sym, d = (e.get('symbol') or '').upper(), nse_pdate(e.get('date', ''))
        if sym in fo and d and d >= now.date() and is_result(e.get('purpose')):
            dates[sym] = min(dates.get(sym, d), d)
    print('nse: %d result filings, %d dates, %d business updates' % (len(filings), len(dates), len(ups)))
    return filings, dates, ups


def bse_part(fo, now):
    filings, dates = [], {}
    s = bse.session()
    m = bse.load_map() or bse.refresh_map(s)      # map is normally made by the daily run
    c2s = bse.code_to_symbol(m)
    id2s = {r['bse_id'].upper(): sym for sym, r in m.items() if r.get('bse_id')}
    for x in bse.announcements(s, now.date() - dt.timedelta(days=1), now.date(), max_pages=30):
        sym = c2s.get(x['code'])
        if sym in fo and x['time']:
            filings.append((sym, x['time'], x['head'][:160], x['url']))
    for code, sid, d in bse.forthcoming(s):
        sym = c2s.get(code) or id2s.get(sid)
        if sym in fo and d >= now.date():
            dates[sym] = min(dates.get(sym, d), d)
    print('bse: %d result filings, %d dates' % (len(filings), len(dates)))
    return filings, dates


def bse_updates(fo, now):
    """business updates filed at BSE since yesterday: COALINDIA files there first, and not always at NSE"""
    if business_updates.LAST_DAY + 1 < now.day < 28:
        return []
    try:
        import live_feed
        c2s = bse.code_to_symbol(bse.load_map())
        rows, day = [], now.date()          # BSE answers an empty list for all companies over more than one day
        for d in (day - dt.timedelta(days=1), day):
            rows += live_feed.bse_news(bse.session(), d, d, c2s, pages=40)
        ups = business_updates.pick_items(rows, fo)
        print('bse: %d announcements, business updates: %s' % (len(rows), ', '.join('%s %s' % (s, t) for s, t, _ in ups)))
        return ups
    except Exception as e:  # noqa: BLE001
        print('bse business updates failed', repr(e)[:160])
        return []


def tg_token():
    """the secret as pasted: spaces, quotes or a leading 'bot' are removed"""
    t = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip().strip('"\'').strip()
    return t[3:] if t.lower().startswith('bot') else t


def telegram(text, force=False):
    tok, chat = tg_token(), (os.environ.get('TELEGRAM_CHAT_ID') or '').strip()
    if not tok or not chat or (DRY_RUN and not force):
        return False
    try:
        r = requests.post('https://api.telegram.org/bot%s/sendMessage' % tok, timeout=20,
                          data={'chat_id': chat, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'})
        if r.status_code != 200:
            print('telegram failed', r.status_code, r.text[:200])
        time.sleep(1.1)          # Telegram allows about 1 message a second per chat
        return r.status_code == 200
    except requests.RequestException as e:
        print('telegram failed', type(e).__name__)
        return False


def test_telegram():
    print('TELEGRAM_BOT_TOKEN set:', bool(os.environ.get('TELEGRAM_BOT_TOKEN')), '| TELEGRAM_CHAT_ID set:', bool(os.environ.get('TELEGRAM_CHAT_ID')))
    tok = tg_token()
    if tok:
        me = requests.get('https://api.telegram.org/bot%s/getMe' % tok, timeout=20)
        print('token check:', 'OK, bot @%s' % me.json()['result']['username'] if me.status_code == 200 else
              'Telegram does not know this token (%s): copy the newest token from BotFather again' % me.status_code)
        print('token shape: %d characters, %s' % (len(tok), 'looks right' if __import__('re').fullmatch(r'\d{6,12}:[\w-]{30,}', tok) else 'NOT number:letters'))
    if tok and not os.environ.get('TELEGRAM_CHAT_ID'):
        # help find the chat id: chats that wrote to the bot (send the bot any message first)
        try:
            ups = requests.get('https://api.telegram.org/bot%s/getUpdates' % tok, timeout=20).json().get('result', [])
            chats = {}
            for u in ups:
                c = (u.get('message') or u.get('channel_post') or u.get('my_chat_member') or {}).get('chat') or {}
                if c.get('id'):
                    chats[c['id']] = c.get('title') or c.get('first_name') or c.get('username') or ''
            print('chats that wrote to the bot (put the id in TELEGRAM_CHAT_ID):', chats or 'none yet, send the bot a message first')
        except (requests.RequestException, ValueError) as e:
            print('getUpdates failed', type(e).__name__)
    ok = telegram('✅ GSKK VolEdge: Telegram result alerts are working.', force=True)
    print('telegram test sent:', ok)
    if not ok:
        raise SystemExit('Telegram test failed')


def save_found(results):
    """add new result days to data/results_live.csv (with the first filing time); -> how many were added"""
    have, old = set(), []
    if os.path.exists(FOUND):
        with open(FOUND) as f:
            old = list(csv.DictReader(f))
            have = {(r['symbol'], r['date']) for r in old}
    new = sorted({(it['s'], it['d'], ' + '.join(it['src']), it['head'][:80], it['t']) for it in results if (it['s'], it['d']) not in have})
    if new:
        with open(FOUND, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['symbol', 'date', 'source', 'purpose', 'time'])
            w.writerows([r['symbol'], r['date'], r['source'], r['purpose'], r.get('time') or ''] for r in old)
            w.writerows(new)
        print('results_live.csv: +%d (%s)' % (len(new), ', '.join(n[0] for n in new)))
    return len(new)


def save_dates(dates):
    """data/results_upcoming.csv = the result dates NSE / BSE list right now ({sym: {nse, bse}}), so a date announced
    after the daily run is on the Results pages at once, not only the next evening; -> how many are new or changed"""
    old = {}
    if os.path.exists(DATES):
        with open(DATES) as f:
            old = {r['symbol']: r for r in csv.DictReader(f)}
    rows = [{'symbol': s, 'date': v['nse'] or v['bse'], 'purpose': 'Result date (%s)' % ' + '.join(k.upper() for k in ('nse', 'bse') if v[k]),
             'nse': v['nse'] or '', 'bse': v['bse'] or ''} for s, v in sorted(dates.items())]
    if rows == list(old.values()):
        return 0
    with open(DATES, 'w', newline='') as f:
        w = csv.DictWriter(f, ['symbol', 'date', 'purpose', 'nse', 'bse'])
        w.writeheader()
        w.writerows(rows)
    new = [r['symbol'] for r in rows if (old.get(r['symbol']) or {}).get('date') != r['date']]
    print('results_upcoming.csv: %d dates, %d new or changed (%s)' % (len(rows), len(new), ', '.join(new)))
    return len(new)


def save_updates(ups):
    """new business updates go to data/business_updates.csv, with one Telegram message for all of them"""
    new = business_updates.add(ups)
    if not new:
        return 0
    lines = ['%s: %s, %s' % (html.escape(s), business_updates.TYPES[k], dmy(t.date().isoformat()) + t.strftime(' %H:%M')) for s, t, k in new]
    print('business_updates.csv: +%d' % len(new), ', '.join(s for s, _, _ in new))
    telegram('📊 <b>Business update published</b>\n' + '\n'.join(lines))
    return len(new)


def dmy(d):
    return d[8:10] + '-' + d[5:7] + '-' + d[:4]


def main():
    now = dt.datetime.now(IST).replace(tzinfo=None)
    fo = set(bse.fo_names())
    prev = None
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT))
        except ValueError:
            pass
    nf, nd, ups = nse_part(fo, now)
    bf, bd = bse_part(fo, now)
    ups += bse_updates(fo, now)
    if not (nf or nd or bf or bd):
        raise SystemExit('NSE and BSE gave no data')
    # one item per company per day, with the source(s) where it was filed
    # items saved by an older, looser filter are dropped again
    items = {it['id']: it for it in (prev or {}).get('items', []) if not (it['k'] == 'result' and is_noise(it.get('head')))}
    for src, rows in (('NSE', nf), ('BSE', bf)):
        for sym, t, head, url in sorted(rows, key=lambda r: r[1]):
            iid = 'R:%s:%s' % (sym, t.date().isoformat())
            it = items.setdefault(iid, {'id': iid, 'k': 'result', 's': sym, 'd': t.date().isoformat(), 't': t.strftime('%Y-%m-%d %H:%M'),
                                        'src': [], 'head': head, 'url': {}, 'seen': now.strftime('%Y-%m-%d %H:%M')})
            if src not in it['src']:
                it['src'].append(src)
                it['url'][src] = url
            it['t'] = min(it['t'], t.strftime('%Y-%m-%d %H:%M'))
    # result dates: NSE and BSE side by side; a new or changed date is an alert too
    old_dates = (prev or {}).get('dates', {})
    # one exchange failed this time: keep its last known dates instead of dropping them
    for src, d in (('nse', nd), ('bse', bd)):
        if not d:
            for sym, o in old_dates.items():
                if o.get(src) and o[src] >= now.date().isoformat():
                    d[sym] = dt.date.fromisoformat(o[src])
    dates = {}
    for sym in sorted(set(nd) | set(bd)):
        n, b = nd.get(sym), bd.get(sym)
        dates[sym] = {'nse': n.isoformat() if n else None, 'bse': b.isoformat() if b else None}
        o = old_dates.get(sym) or {}
        best = (n or b).isoformat()
        if prev is not None and best not in (o.get('nse'), o.get('bse')):
            iid = 'D:%s:%s' % (sym, best)
            items.setdefault(iid, {'id': iid, 'k': 'date', 's': sym, 'd': now.date().isoformat(), 't': now.strftime('%Y-%m-%d %H:%M'),
                                   'rd': best, 'src': [x for x, v in (('NSE', n), ('BSE', b)) if v], 'head': '', 'url': {},
                                   'seen': now.strftime('%Y-%m-%d %H:%M')})
    # first day a result date is seen = its announce day, for the Result IV dashboard (earliest day is kept)
    if not DRY_RUN:
        try:
            announced.merge([(sym, v['nse'] or v['bse'], now.date(), 'live') for sym, v in dates.items()])
        except OSError as e:
            print('announce days not saved', e)
    cut = (now.date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    items = {k: v for k, v in items.items() if v['d'] >= cut}
    sent = set((prev or {}).get('sent', []))
    new = [it for it in sorted(items.values(), key=lambda x: x['t']) if it['id'] not in sent]
    if prev is None:
        print('first run: %d items saved, no Telegram messages' % len(new))
    else:
        for it in new:
            if it['k'] == 'result':
                msg = '🔔 <b>New result: %s</b>\n%s · %s\n%s' % (it['s'], ' + '.join(it['src']), dmy(it['t'][:10]) + it['t'][10:], html.escape(it['head']))
                for src, u in it['url'].items():
                    if u:
                        msg += '\n%s: %s' % (src, html.escape(u))
            else:
                msg = '📅 <b>Result date: %s → %s</b>\nAnnounced on %s' % (it['s'], dmy(it['rd']), ' + '.join(it['src']))
            print(msg.replace('\n', ' | '))
            telegram(msg)
    out = {'t': now.strftime('%Y-%m-%d %H:%M'), 'season': now.month in SEASON,
           'items': sorted(items.values(), key=lambda x: x['t'], reverse=True), 'dates': dates,
           'sent': sorted(set(items) | {i for i in sent if i.split(':')[-1] >= cut})}
    if DRY_RUN:
        print(json.dumps(out)[:2000])
        return
    if save_updates(ups) and os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write('updates=true\n')     # the workflow then makes the Business Update Alert page again
    added = save_found([it for it in items.values() if it['k'] == 'result'])
    added += save_dates(dates)
    if added and os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write('rebuild=true\n')     # the workflow then rebuilds the Results, Scanner, Alerts and IV pages
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    print('result_live: %d items, %d new, %d dates' % (len(items), len(new), len(dates)))


def show(sym):
    """print one company's NSE and BSE announcements of the last 7 days (Actions -> Run workflow -> symbol)"""
    sym, now = sym.strip().upper(), dt.datetime.now(IST).replace(tzinfo=None)
    a = (now - dt.timedelta(days=7)).strftime('%d-%m-%Y')
    s = nse_session()
    print('== NSE announcements', sym)
    for x in nse_get(s, 'https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=%s&from_date=%s&to_date=%s'
                     % (sym, a, now.strftime('%d-%m-%Y'))) or []:
        print(x.get('an_dt'), '|', x.get('desc'), '|', (x.get('attchmntText') or '')[:300], '|', x.get('attchmntFile'),
              '| counted as result:', is_result_filing(x.get('desc'), x.get('attchmntText')))
    code = (bse.load_map().get(sym) or {}).get('code')
    print('== BSE announcements', sym, code)
    if code:
        b = bse.session()
        for cat in ('Result', 'Board Meeting', 'Company Update', '-1'):
            d = bse.get(b, 'AnnSubCategoryGetData/w', pageno=1, strCat=cat, strPrevDate=(now - dt.timedelta(days=7)).strftime('%Y%m%d'),
                        strScrip=code, strSearch='P', strToDate=now.strftime('%Y%m%d'), strType='C', subcategory=-1)
            for x in (d or {}).get('Table') or []:
                print(cat, '|', x.get('NEWS_DT'), '|', x.get('CATEGORYNAME'), '|', x.get('NEWSSUB'), '|', (x.get('HEADLINE') or '')[:300])


if __name__ == '__main__':
    if os.environ.get('SHOW_SYMBOL'):
        show(os.environ['SHOW_SYMBOL'])
    elif os.environ.get('TEST_TELEGRAM'):
        test_telegram()
    else:
        main()
