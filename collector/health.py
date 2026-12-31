"""Health check: finds problems BEFORE they stop the website's data, and tells the admin on Telegram.

  python collector/health.py morning   -> 08:00 IST on weekdays: every check, and one Telegram summary
                                          (always sent, so a missing morning message is itself a warning)
  python collector/health.py evening   -> 18:30 IST every day: every check, Telegram only for NEW problems

Checks (each one is independent; a check that crashes is reported, it never stops the others):
  Angel One  : login with the saved API key / client code / PIN / TOTP, one NIFTY price, scrip master,
               next month expiry listed, F&O scripts added / removed (and a sector missing for a new one)
  NSE / BSE  : the ban list file, the F&O lot file, the event calendar API, the BSE results API still answer
               in the format the collectors read
  Data       : IV, prices, news, Market Eye and the data stamp are fresh (NSE trading holidays are skipped)
  Supabase   : reachable, storage used of the free 1 GB, download (egress) estimate of the free 5 GB a month
  GitHub     : every workflow is on, the key workflows ran recently, the keep-alive job ran this week
  Telegram   : the bot token works (otherwise alerts only show on the Admin page)

The result is saved as docs/data/health.json (Supabase) for the Admin page.
Env: ANGEL_*, SUPABASE_URL, SUPABASE_SECRET_KEY, TELEGRAM_*, GH_TOKEN + GITHUB_REPOSITORY (set by Actions).
"""
import csv
import datetime as dt
import json
import os
import sys
import traceback

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alert  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = os.path.join(ROOT, 'docs', 'data')
OUT = os.path.join(LOCAL, 'health.json')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)
TODAY = NOW.date()
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
      'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9'}

STORAGE_LIMIT_MB = 1024           # Supabase free plan: 1 GB file storage
EGRESS_LIMIT_GB = 5.0             # Supabase free plan: 5 GB download a month
EGRESS_PER_MEMBER_GB = 0.08       # README estimate: 30 members = about 2-2.5 GB a month
OK, WARN, BAD = 0, 1, 2

items = []
state = {}                        # extra data kept for the next run (F&O list)


def add(key, lvl, en, gu, fix_en='', fix_gu=''):
    items.append({'k': key, 'lvl': lvl, 'en': en, 'gu': gu, 'fix_en': fix_en, 'fix_gu': fix_gu})
    print(['OK  ', 'WARN', 'BAD '][lvl], key, '-', en, ('| fix: ' + fix_en) if fix_en and lvl else '')


def check(key, name):
    """decorator: a check that crashes becomes a warning, the rest still run"""
    def wrap(fn):
        def run(*a):
            try:
                return fn(*a)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                add(key, WARN, '%s check could not run (%s)' % (name, type(e).__name__),
                    '%s ચેક ચાલી ન શક્યો (%s)' % (name, type(e).__name__),
                    'Open the Health run log in GitHub Actions.', 'GitHub Actions માં Health run નો log જુઓ.')
        return run
    return wrap


# ------------------------------------------------------------------ trading days

HOLIDAYS = set()


def load_holidays():
    """NSE F&O trading holidays of this year (also a check that the NSE API answers)"""
    try:
        s = requests.Session()
        s.headers.update(UA)
        s.get('https://www.nseindia.com/', timeout=30)
        r = s.get('https://www.nseindia.com/api/holiday-master?type=trading', timeout=30)
        j = r.json()
        for rows in j.values():
            for x in rows if isinstance(rows, list) else []:
                try:
                    HOLIDAYS.add(dt.datetime.strptime(x['tradingDate'], '%d-%b-%Y').date())
                except (KeyError, ValueError, TypeError):
                    pass
    except Exception as e:  # noqa: BLE001
        print('holidays: NSE did not answer', type(e).__name__)
    import nse_holidays
    nse_holidays.fill(HOLIDAYS, dt.datetime.now(IST).year)
    print('holidays this year:', len(HOLIDAYS))


def trading(d):
    return d.weekday() < 5 and d not in HOLIDAYS


def prev_trading(d):
    d -= dt.timedelta(days=1)
    while not trading(d):
        d -= dt.timedelta(days=1)
    return d


def last_due_day():
    """the last day whose data should be there now: today after the daily run (16:30), else the trading day before"""
    if trading(TODAY) and NOW.hour * 60 + NOW.minute >= 16 * 60 + 30:
        return TODAY
    return prev_trading(TODAY)


def dmy(d):
    return d.strftime('%d-%m-%Y') if d else '-'


# ------------------------------------------------------------------ Supabase

def bucket():
    url, key = os.environ.get('SUPABASE_URL'), os.environ.get('SUPABASE_SECRET_KEY')
    if not url or not key:
        return None, None
    from supabase import create_client
    c = create_client(url, key)
    return c, c.storage.from_('data')


def list_meta(b, prefix=''):
    out, off = [], 0
    while True:
        rows = b.list(prefix, {'limit': 1000, 'offset': off})
        for it in rows:
            path = (prefix + '/' if prefix else '') + it['name']
            if it.get('id') is None:
                out += list_meta(b, path)
            else:
                out.append((path, (it.get('metadata') or {}).get('size') or 0, it.get('updated_at') or ''))
        if len(rows) < 1000:
            return out
        off += 1000


def utc_iso(v):
    try:
        return dt.datetime.fromisoformat(v.replace('Z', '+00:00')).astimezone(IST)
    except (ValueError, AttributeError):
        return None


FILES = {}       # path -> (size, updated time IST)


@check('supabase', 'Supabase')
def check_supabase():
    c, b = bucket()
    if not b:
        add('supabase', WARN, 'Supabase secrets are not set here', 'અહીં Supabase secret સેટ નથી',
            'GitHub → Settings → Secrets: SUPABASE_URL, SUPABASE_SECRET_KEY.', 'GitHub → Settings → Secrets માં SUPABASE_URL, SUPABASE_SECRET_KEY ઉમેરો.')
        return None
    try:
        files = list_meta(b)
    except Exception as e:  # noqa: BLE001
        msg = str(e)[:120]
        paused = 'pause' in msg.lower() or '540' in msg
        add('supabase', BAD, 'Supabase does not answer%s: %s' % (' (project paused?)' if paused else '', msg),
            'Supabase જવાબ નથી આપતું%s: %s' % (' (પ્રોજેક્ટ pause?)' if paused else '', msg),
            'Open supabase.com → your project. If it says Paused, press Restore.',
            'supabase.com → તમારો પ્રોજેક્ટ ખોલો. Paused લખ્યું હોય તો Restore દબાવો.')
        return None
    for p, size, up in files:
        FILES[p] = (size, utc_iso(up))
    mb = sum(s for _, s, _ in files) / 1e6
    pct = mb / STORAGE_LIMIT_MB * 100
    lvl = BAD if pct >= 90 else WARN if pct >= 70 else OK
    add('storage', lvl, 'Supabase storage: %.0f MB of 1 GB (%.0f%%)' % (mb, pct),
        'Supabase સ્ટોરેજ: 1 GB માંથી %.0f MB (%.0f%%)' % (mb, pct),
        'Tell Claude to clean old files, or move to the Supabase Pro plan.',
        'Claude ને જૂની ફાઇલો સાફ કરવા કહો, અથવા Supabase Pro પ્લાન લો.')
    return c


@check('egress', 'Supabase download')
def check_egress(c):
    if not c:
        return
    rows = c.table('members').select('plan,expires_on').execute().data or []
    act = [r for r in rows if r.get('plan') != 'blocked' and (not r.get('expires_on') or r['expires_on'] >= TODAY.isoformat())]
    est = len(act) * EGRESS_PER_MEMBER_GB
    pct = est / EGRESS_LIMIT_GB * 100
    lvl = BAD if pct >= 90 else WARN if pct >= 70 else OK
    add('egress', lvl, 'Active members: %d. Download estimate: about %.1f GB of 5 GB a month (%.0f%%)' % (len(act), est, pct),
        'ચાલુ મેમ્બર: %d. ડાઉનલોડ અંદાજ: મહિને 5 GB માંથી આશરે %.1f GB (%.0f%%)' % (len(act), est, pct),
        'Check the real number in Supabase → Usage → Egress. Near 5 GB: Pro plan, or ask Claude to make the site lighter.',
        'સાચો આંકડો Supabase → Usage → Egress માં જુઓ. 5 GB નજીક હોય તો Pro પ્લાન લો અથવા Claude ને સાઇટ હળવી કરવા કહો.')


@check('watchdog', 'Supabase watchdog')
def check_watchdog(c):
    """the every-minute data save alert inside Supabase (supabase/setup.sql part 12): give it the NSE holidays,
    and see that it runs and can send"""
    if not c:
        return
    try:
        cfg = {r['k']: r['v'] for r in c.table('wd_config').select('k,v').execute().data or []}
    except Exception:  # noqa: BLE001
        add('watchdog', WARN, 'The every-minute save alert in Supabase is not set up', 'Supabase માં દર મિનિટનું save alert હજુ સેટ નથી',
            'Supabase → SQL Editor: run part 12 of supabase/setup.sql, then its 2 Telegram lines.',
            'Supabase → SQL Editor માં supabase/setup.sql નો ભાગ 12 Run કરો, પછી તેની 2 Telegram લાઇન.')
        return
    if HOLIDAYS:
        c.table('wd_holidays').upsert([{'d': d.isoformat()} for d in sorted(HOLIDAYS)]).execute()
    last = utc_iso(cfg.get('last_run', '').replace(' ', 'T'))
    if not cfg.get('tg_token') or not cfg.get('tg_chat'):
        add('watchdog', WARN, 'The Supabase save alert has no Telegram token / chat id', 'Supabase save alert માં Telegram token / chat id નથી',
            'Run the 2 Telegram lines at the end of part 12 of supabase/setup.sql.', 'supabase/setup.sql ના ભાગ 12 ના અંતની 2 Telegram લાઇન Run કરો.')
    elif not last or (NOW - last).total_seconds() > 15 * 60:
        add('watchdog', BAD, 'The Supabase save alert has not run since %s' % (last.strftime('%d-%m %H:%M') if last else 'ever'),
            'Supabase save alert %s થી ચાલ્યું નથી' % (last.strftime('%d-%m %H:%M') if last else 'ક્યારેય'),
            'Supabase → Integrations → Cron: the job gskk-watchdog must be active. Or run part 12 again.',
            'Supabase → Integrations → Cron માં gskk-watchdog job ચાલુ હોવી જોઈએ. અથવા ભાગ 12 ફરી Run કરો.')
    else:
        add('watchdog', OK, 'Supabase save alert runs every minute (last %s)' % last.strftime('%H:%M'),
            'Supabase save alert દર મિનિટે ચાલે છે (છેલ્લું %s)' % last.strftime('%H:%M'))


def get_json(b, path):
    try:
        return json.loads(b.download(path))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ data freshness

@check('fresh', 'Data freshness')
def check_fresh():
    _, b = bucket()
    if not b or not FILES:
        return
    due = last_due_day()
    # IV: every slot of the last trading day
    sym = get_json(b, 'sym/NIFTY.json') or {}
    ivs = [ts for ts, _ in sym.get('iv', [])]
    last_iv = ivs[-1] if ivs else ''
    day_iv = {ts[11:16] for ts in ivs if ts[:10] == due.isoformat()}
    miss = [s for s in alert.SLOTS if s not in day_iv]
    if last_iv[:10] < due.isoformat():
        add('iv', BAD, 'No IV saved on %s (last IV %s)' % (dmy(due), last_iv or 'none'),
            '%s ના દિવસે IV સેવ નથી થઈ (છેલ્લી IV %s)' % (dmy(due), last_iv or 'નથી'),
            'GitHub → Actions → Collect ATM IV: open the red run. Most often the Angel One login (see the Angel check).',
            'GitHub → Actions → Collect ATM IV માં લાલ run ખોલો. મોટે ભાગે Angel One login નો પ્રોબ્લેમ હોય (Angel ચેક જુઓ).')
    elif miss:
        add('iv', WARN, 'IV of %s: slot %s missing' % (dmy(due), ', '.join(miss)),
            '%s ની IV: slot %s ખૂટે છે' % (dmy(due), ', '.join(miss)),
            'GitHub started a run late or skipped it. Nothing to do if it is rare.',
            'GitHub એ run મોડો ચલાવ્યો કે છોડ્યો. ક્યારેક જ થાય તો કંઈ કરવાનું નથી.')
    else:
        add('iv', OK, 'IV: all %d slots of %s saved' % (len(alert.SLOTS), dmy(due)),
            'IV: %s ના બધા %d slot સેવ' % (dmy(due), len(alert.SLOTS)))
    # daily prices
    px = get_json(b, 'px/NIFTY.json') or {}
    last_px = (px.get('d') or [['']])[-1][0][:10]
    if last_px < due.isoformat():
        add('prices', BAD, 'Daily prices not saved for %s (last %s)' % (dmy(due), last_px or 'none'),
            '%s ના daily ભાવ સેવ નથી (છેલ્લા %s)' % (dmy(due), last_px or 'નથી'),
            'GitHub → Actions → Daily prices, results, analytics: open the last run.',
            'GitHub → Actions → Daily prices, results, analytics નો છેલ્લો run ખોલો.')
    else:
        add('prices', OK, 'Daily prices saved up to %s' % last_px, 'Daily ભાવ %s સુધી સેવ' % last_px)
    # files with a fixed refresh time
    def age_h(p):
        t = FILES.get(p, (0, None))[1]
        return (NOW - t).total_seconds() / 3600 if t else None
    a = age_h('news.json')
    if a is None or a > 3:
        add('news', BAD, 'News not updated for %s hours' % ('many' if a is None else '%.0f' % a),
            'ન્યૂઝ %s કલાકથી અપડેટ નથી' % ('ઘણા' if a is None else '%.0f' % a),
            'GitHub → Actions → News, global markets and alerts: open the last run.',
            'GitHub → Actions → News, global markets and alerts નો છેલ્લો run ખોલો.')
    else:
        add('news', OK, 'News updated %.0f min ago' % (a * 60), 'ન્યૂઝ %.0f મિનિટ પહેલા અપડેટ' % (a * 60))
    t = FILES.get('live_eye_d.json', (0, None))[1]
    eye_day = TODAY if trading(TODAY) and NOW.hour >= 16 else prev_trading(TODAY)
    if not t or t.date() < eye_day:
        add('eye', WARN, 'Market Eye did not update on %s (last %s)' % (dmy(eye_day), t.strftime('%d-%m %H:%M') if t else 'never'),
            'Market Eye %s ના દિવસે અપડેટ નથી થયું (છેલ્લું %s)' % (dmy(eye_day), t.strftime('%d-%m %H:%M') if t else 'ક્યારેય નહીં'),
            'GitHub → Actions → Live news and Market Eye. If the Oracle server is used: Oracle console → Instances → Start.',
            'GitHub → Actions → Live news and Market Eye જુઓ. Oracle server હોય તો Oracle console → Instances → Start.')
    else:
        add('eye', OK, 'Market Eye updated %s' % t.strftime('%d-%m %H:%M'), 'Market Eye અપડેટ %s' % t.strftime('%d-%m %H:%M'))
    news = get_json(b, 'news.json') or {}
    ban = news.get('ban') or {}
    try:
        bday = dt.date.fromisoformat(ban.get('date') or '')
    except ValueError:
        bday = None
    # NSE publishes the next day's ban list in the evening: the list may be dated one trading day ahead
    if not bday or bday < prev_trading(due):
        add('ban', WARN, 'F&O ban list is old (date %s)' % (dmy(bday) if bday else 'none'),
            'F&O ban list જૂની છે (તારીખ %s)' % (dmy(bday) if bday else 'નથી'),
            'NSE may have changed its ban file (see the NSE check). Tell Claude.',
            'NSE એ ban ફાઇલ બદલી હોઈ શકે (NSE ચેક જુઓ). Claude ને કહો.')
    else:
        add('ban', OK, 'F&O ban list of %s (%d in ban)' % (dmy(bday), len(ban.get('syms') or [])),
            '%s ની F&O ban list (%d ban માં)' % (dmy(bday), len(ban.get('syms') or [])))


# ------------------------------------------------------------------ NSE / BSE formats

@check('nse', 'NSE / BSE')
def check_sources():
    s = requests.Session()
    s.headers.update(UA)
    bad = []

    def probe(name, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            bad.append('%s: no answer (%s)' % (name, type(e).__name__))
    probe('NSE home page', lambda: s.get('https://www.nseindia.com/', timeout=30))
    def ban():
        # first line has the date, then "n,SYMBOL" rows (fetch_news.ban_list)
        r = s.get('https://nsearchives.nseindia.com/content/fo/fo_secban.csv', timeout=30)
        if r.status_code != 200 or '-' not in (r.text.splitlines() or [''])[0]:
            bad.append('ban file (fo_secban.csv) %s' % r.status_code)

    def lots():
        # symbol in the 2nd column (fetch_news.fo_names)
        r = s.get('https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv', timeout=30)
        n = sum(1 for line in r.text.splitlines()[1:] if len(line.split(',')) > 1 and line.split(',')[1].strip().isupper()) if r.status_code == 200 else 0
        if n < 100:
            bad.append('F&O lot file (fo_mktlots.csv): %d scripts' % n)

    def calendar():
        # fetch_results.py reads symbol / date / purpose
        s.headers['Referer'] = 'https://www.nseindia.com/companies-listing/corporate-filings-event-calendar'
        r = s.get('https://www.nseindia.com/api/event-calendar?index=equities', timeout=40)
        try:
            ev = r.json()
        except ValueError:
            bad.append('NSE event calendar: no answer (%s)' % r.status_code)
            return
        if not isinstance(ev, list) or (ev and not {'symbol', 'date', 'purpose'} <= set(ev[0])):
            bad.append('NSE event calendar: new format')

    def bse_results():
        import bse
        if bse.get(bse.session(), 'Corpforthresults/w') is None:
            bad.append('BSE results API: no answer')
    probe('NSE ban file', ban)
    probe('NSE lot file', lots)
    probe('NSE event calendar', calendar)
    probe('BSE results API', bse_results)
    if bad:
        add('nse', WARN, 'NSE / BSE changed or did not answer: ' + '; '.join(bad),
            'NSE / BSE માં બદલાવ અથવા જવાબ નથી: ' + '; '.join(bad),
            'If it is still there at the next check, tell Claude: the website reads these files.',
            'આગલા ચેકમાં પણ રહે તો Claude ને કહો: વેબસાઇટ આ ફાઇલો વાંચે છે.')
    else:
        add('nse', OK, 'NSE ban / lot files, event calendar and BSE results answer in the known format',
            'NSE ban / lot ફાઇલ, event calendar અને BSE results બરાબર જવાબ આપે છે')


# ------------------------------------------------------------------ Angel One

@check('angel', 'Angel One')
def check_angel(prev):
    need = ['ANGEL_API_KEY', 'ANGEL_CLIENT_CODE', 'ANGEL_PIN', 'ANGEL_TOTP_SECRET']
    if not all(os.environ.get(k) for k in need):
        add('angel', BAD, 'Angel One secrets missing: ' + ', '.join(k for k in need if not os.environ.get(k)),
            'Angel One secret ખૂટે છે: ' + ', '.join(k for k in need if not os.environ.get(k)),
            'GitHub → Settings → Secrets and variables → Actions.', 'GitHub → Settings → Secrets and variables → Actions માં ઉમેરો.')
        return
    import fetch_iv
    api = fetch_iv.Angel()
    try:
        api.login(tries=2)
    except Exception as e:  # noqa: BLE001
        msg = str(e)[:160]
        add('angel', BAD, 'Angel One login FAILED: %s' % msg, 'Angel One login નથી થતું: %s' % msg,
            'Log in to the Angel One app. If the PIN changed: update the ANGEL_PIN secret. If the TOTP was set up again: '
            'update ANGEL_TOTP_SECRET. If the API key is invalid: smartapi.angelbroking.com → My Apps → new key → ANGEL_API_KEY. '
            'Then run the Live server setup again if the Oracle server is used.',
            'Angel One app માં login કરી જુઓ. PIN બદલ્યો હોય તો ANGEL_PIN secret બદલો. TOTP ફરી સેટ કર્યો હોય તો ANGEL_TOTP_SECRET બદલો. '
            'API key ખોટી હોય તો smartapi.angelbroking.com → My Apps → નવી key → ANGEL_API_KEY. Oracle server હોય તો Live server setup ફરી ચલાવો.')
        return
    px = api.ltp({'NSE': [fetch_iv.INDEX_TOKENS['NIFTY']]}).get(fetch_iv.INDEX_TOKENS['NIFTY'])
    if not px:
        add('angel', BAD, 'Angel One login works but prices do not come', 'Angel One login થાય છે પણ ભાવ નથી આવતા',
            'Check smartapi.angelbroking.com for an API notice, or tell Claude.', 'smartapi.angelbroking.com પર નોટિસ જુઓ, અથવા Claude ને કહો.')
    else:
        add('angel', OK, 'Angel One login OK, NIFTY %.2f' % px, 'Angel One login બરાબર, NIFTY %.2f' % px)
    # scrip master: expiries and the F&O list
    names, expiries, spot, *_ = fetch_iv.load_master()
    state['fo'] = names
    if len(names) < 100:
        add('master', BAD, 'Angel scrip master has only %d F&O scripts' % len(names),
            'Angel scrip master માં ફક્ત %d F&O script છે' % len(names),
            'Angel may have changed the file. Tell Claude.', 'Angel એ ફાઇલ બદલી હોઈ શકે. Claude ને કહો.')
        return
    nexp = sorted(e for e in expiries.get('NIFTY', ()) if e >= TODAY)
    # the IV run needs next month's contracts only in the last NEXT_DAYS before expiry (a script leaving F&O has none)
    near = bool(nexp) and (nexp[0] - TODAY).days <= fetch_iv.NEXT_DAYS
    one = [n for n in names if near and len([e for e in expiries[n] if e >= TODAY]) < 2]
    # index price tokens (FINNIFTY, MIDCPNIFTY ...) are not in the cash list: only stocks are checked
    no_spot = [n for n in names if not spot.get(n) and 'NIFTY' not in n and n not in fetch_iv.BSE_INDEX]
    msgs_en, msgs_gu = [], []      # problems (yellow)
    info_en, info_gu = [], []      # known F&O changes: shown as information, not as a problem
    if one:
        info_en.append('no next month contracts, so leaving F&O after this expiry: %s. Its IV, price and result '
                       'history stay saved and are used again if it comes back' % ', '.join(one))
        info_gu.append('આવતા મહિનાના contract નથી, એટલે આ expiry પછી F&O માંથી નીકળે છે: %s. તેની IV, ભાવ અને result '
                       'નો જૂનો ડેટા સચવાયેલો રહેશે, ફરી F&O માં આવે તો એ જ ડેટા વપરાશે' % ', '.join(one))
    if no_spot:
        msgs_en.append('no cash price token for %s' % ', '.join(no_spot[:6]))
        msgs_gu.append('%s નો cash ભાવ token નથી' % ', '.join(no_spot[:6]))
    old = set(prev.get('fo') or [])
    sectors = set()
    for name in ('sectors.csv', 'sectors_extra.csv'):
        with open(os.path.join(ROOT, 'data', name)) as f:
            sectors |= {r['symbol'] for r in csv.DictReader(f)}
    if old:
        new, gone = sorted(set(names) - old), sorted(old - set(names))
        nosec = [n for n in new if n not in sectors]
        if new:
            info_en.append('NEW in F&O: %s (IV starts by itself, price history is downloaded at the next daily run)' % ', '.join(new))
            info_gu.append('F&O માં નવી: %s (IV આપોઆપ શરૂ, ભાવનો જૂનો ડેટા આગલા daily run માં આવી જશે)' % ', '.join(new))
        if nosec:
            msgs_en.append('no sector yet for the new script %s' % ', '.join(nosec))
            msgs_gu.append('નવી script %s નો sector હજુ નથી' % ', '.join(nosec))
        if gone:
            info_en.append('left F&O: %s (history kept)' % ', '.join(gone))
            info_gu.append('F&O માંથી નીકળી: %s (જૂનો ડેટા સચવાયેલો)' % ', '.join(gone))
    if info_en:
        add('fo_info', OK, 'F&O list: ' + '; '.join(info_en), 'F&O લિસ્ટ: ' + '; '.join(info_gu))
        items[-1]['info'] = True
    if msgs_en:
        add('master', WARN, 'F&O list: ' + '; '.join(msgs_en), 'F&O લિસ્ટ: ' + '; '.join(msgs_gu),
            'Tell Claude to add the sector (data/sectors_extra.csv).',
            'Sector ઉમેરવા Claude ને કહો (data/sectors_extra.csv).')
    else:
        add('master', OK, '%d F&O scripts, NIFTY expiries %s' % (len(names), ', '.join(e.strftime('%d-%b') for e in nexp[:3])),
            '%d F&O script, NIFTY expiry %s' % (len(names), ', '.join(e.strftime('%d-%b') for e in nexp[:3])))


# ------------------------------------------------------------------ GitHub

KEY_RUNS = [   # workflow file, name, max hours since the last good run (None = once per trading day)
    ('collect-iv.yml', 'Collect ATM IV', None),
    ('daily.yml', 'Daily prices, results, analytics', None),
    ('news.yml', 'News, global markets and alerts', 4),
    ('keepalive.yml', 'Keep scheduled jobs on', 24 * 8),
]


@check('github', 'GitHub Actions')
def check_github():
    repo, tok = os.environ.get('GITHUB_REPOSITORY'), os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if not repo or not tok:
        print('github: no repo / token, skipped')
        return
    h = {'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json'}
    api = 'https://api.github.com/repos/' + repo
    wfs = requests.get(api + '/actions/workflows?per_page=100', headers=h, timeout=30).json().get('workflows', [])
    off = [w['name'] for w in wfs if w['path'].startswith('.github/workflows/') and w['state'] != 'active'
           and not w['name'].lower().startswith('temp')]
    if off:
        add('wf_on', BAD, 'GitHub workflows turned OFF: ' + ', '.join(off), 'GitHub workflow બંધ છે: ' + ', '.join(off),
            'GitHub → Actions → pick the workflow → "Enable workflow". Or run "Keep scheduled jobs on".',
            'GitHub → Actions → workflow પસંદ કરો → "Enable workflow". અથવા "Keep scheduled jobs on" ચલાવો.')
    else:
        add('wf_on', OK, 'All %d GitHub workflows are on' % len(wfs), 'બધા %d GitHub workflow ચાલુ છે' % len(wfs))
    due = last_due_day()
    late = []
    for f, name, hours in KEY_RUNS:
        runs = requests.get(api + '/actions/workflows/%s/runs?per_page=30&status=success' % f, headers=h, timeout=30).json().get('workflow_runs', [])
        t = utc_iso(runs[0]['updated_at']) if runs else None
        ok = bool(t) and ((NOW - t).total_seconds() / 3600 <= hours if hours else t.date() >= due)
        if not ok:
            late.append('%s (last OK %s)' % (name, t.strftime('%d-%m %H:%M') if t else 'never'))
    if late:
        add('runs', BAD, 'No recent good run: ' + '; '.join(late), 'તાજેતરમાં સફળ run નથી: ' + '; '.join(late),
            'GitHub → Actions: open the red runs. githubstatus.com shows if GitHub itself has a problem.',
            'GitHub → Actions માં લાલ run ખોલો. GitHub માં જ તકલીફ હોય તો githubstatus.com પર દેખાય.')
    else:
        add('runs', OK, 'IV, daily, news and keep-alive jobs ran on time', 'IV, daily, news અને keep-alive job સમયસર ચાલ્યા')


# ------------------------------------------------------------------ Telegram

@check('telegram', 'Telegram')
def check_telegram():
    tok = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip().strip('"\'').strip()
    tok = tok[3:] if tok.lower().startswith('bot') else tok
    if not tok or not os.environ.get('TELEGRAM_CHAT_ID'):
        add('telegram', WARN, 'Telegram is not set: alerts show only on the Admin page',
            'Telegram સેટ નથી: alert ફક્ત Admin પેજ પર દેખાશે',
            'README → "Telegram alert": add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.',
            'README → "Telegram alert" પ્રમાણે TELEGRAM_BOT_TOKEN અને TELEGRAM_CHAT_ID ઉમેરો.')
        return
    r = requests.get('https://api.telegram.org/bot%s/getMe' % tok, timeout=20)
    if r.status_code != 200:
        add('telegram', BAD, 'Telegram bot token does not work (%s)' % r.status_code,
            'Telegram bot token કામ નથી કરતો (%s)' % r.status_code,
            '@BotFather → /mybots → API Token, then update TELEGRAM_BOT_TOKEN.', '@BotFather → /mybots → API Token લઈ TELEGRAM_BOT_TOKEN બદલો.')
    else:
        add('telegram', OK, 'Telegram alerts work', 'Telegram alert ચાલુ છે')


# ------------------------------------------------------------------ main

def message(mode, prev):
    bad = [i for i in items if i['lvl']]
    info = [i for i in items if i.get('info')]
    if mode == 'evening':
        was = {(i['k'], i['lvl']) for i in prev.get('items', [])}
        bad = [i for i in bad if (i['k'], i['lvl']) not in was]
        seen = {i['en'] for i in prev.get('items', []) if i.get('info')}
        info = [i for i in info if i['en'] not in seen]
        if not bad and not info:
            return None
    if not bad:
        lines = ['✅ Health check %s: બધું બરાબર (%d ચેક). Angel login, NSE/BSE, Supabase, GitHub OK.' % (NOW.strftime('%d-%m %H:%M'), len(items))]
    else:
        lines = ['🩺 Health check %s: %d પ્રોબ્લેમ%s' % (NOW.strftime('%d-%m %H:%M'), len(bad), ' (નવા)' if mode == 'evening' else '')]
    for i in sorted(bad, key=lambda x: -x['lvl']):
        lines.append('')
        lines.append(('🔴 ' if i['lvl'] == BAD else '🟡 ') + i['gu'])
        if i['fix_gu']:
            lines.append('👉 ' + i['fix_gu'])
    for i in info:
        lines.append('')
        lines.append('ℹ️ ' + i['gu'] + ' (જાણ માટે, કંઈ કરવાનું નથી)')
    text = '\n'.join(lines)
    return text if len(text) < 3800 else text[:3790] + '\n…'


def main():
    mode = (sys.argv[1:] or ['morning'])[0]
    c, b = None, None
    prev = {}
    try:
        _, b = bucket()
        prev = (get_json(b, 'health.json') if b else None) or {}
    except Exception:  # noqa: BLE001
        pass
    if not prev and os.path.exists(OUT):
        prev = json.load(open(OUT))
    # the 08:20 backup run does nothing when the 08:00 run already sent today's summary
    if mode == 'morning' and prev.get('mode') == 'morning' and str(prev.get('t', '')).startswith(TODAY.isoformat()) \
            and not os.environ.get('FORCE'):
        print('health: morning check already done today')
        return
    load_holidays()
    c = check_supabase()
    check_egress(c)
    check_watchdog(c)
    check_fresh()
    check_sources()
    check_angel(prev)
    check_github()
    check_telegram()
    state.setdefault('fo', prev.get('fo') or [])
    out = {'t': NOW.strftime('%Y-%m-%d %H:%M'), 'mode': mode, 'items': items, 'fo': state['fo'],
           'bad': sum(1 for i in items if i['lvl'] == BAD), 'warn': sum(1 for i in items if i['lvl'] == WARN)}
    os.makedirs(LOCAL, exist_ok=True)
    with open(OUT, 'w') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    if os.environ.get('DRY_RUN'):
        print(message(mode, prev))
        return
    if b:
        import store
        try:
            store.put(['health.json'])
        except Exception as e:  # noqa: BLE001
            print('health: could not save', type(e).__name__)
    text = message(mode, prev)
    if text:
        alert.send(text)


if __name__ == '__main__':
    main()
