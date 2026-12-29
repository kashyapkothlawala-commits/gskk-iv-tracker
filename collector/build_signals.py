"""IV Signals page -> docs/data/signals.json

Only the rules that passed the backtest (win 70%+, 300+ trades, still 70%+ in 2025-26, and still 70%+
when price moves are counted 40% bigger to allow for overnight gaps) are shown as SELL signals.
Buy-side setups that did not reach 70% are listed as a watch list with their real backtest numbers.

Backtest: Excel history (IV Jan 2022 - Dec 2026, daily high-low move 2019-2026, result dates 2009+),
about 110 rule variants, ATM straddle P&L modelled from IV and daily range (no brokerage/slippage).
The numbers in STATS come from that run; they are data-based statistics, not advice.

Inputs : docs/data/sym/*.json (IV), docs/data/px/*.json (daily OHLC), result dates, data/sectors.csv
Runs after build_traps.py (hourly and daily), and from build-signals.yml when the rules change.
"""
import csv
import json
import datetime as dt
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_analytics import IST, ROOT, dump, load_iv, load_px, load_results, next_expiry  # noqa: E402
from build_traps import trading_days, with_today  # noqa: E402
from build_summary import nse_holidays, switch_day  # noqa: E402

# backtest results: n = trades, days = distinct dates, win = win %, oos = win % in 2025-26 only,
# safe = win % with price moves counted 40% bigger, avg = average P&L as % of premium, hold = trading days
STATS = {
    'TRAP_SELL': {'side': 'sell', 'pass': 1, 'hold': '1-3', 'n': 3125, 'days': 721, 'win': 78.6, 'win3': 82.8, 'oos': 82.1, 'safe': 74.3, 'avg': 8.6,
                  'en': 'IV jumped 15%+ in one day, no result near, price moved less than IV implies (fake hype)',
                  'gu': 'એક દિવસમાં IV 15%+ વધી, રિઝલ્ટ નજીક નથી, પણ ભાવ IV ના અંદાજ કરતાં ઓછો હાલ્યો (ફેક હાઇપ)'},
    'IV_TOP5_SELL': {'side': 'sell', 'pass': 1, 'hold': '3-5', 'n': 4319, 'days': 484, 'win': 83.5, 'win3': 87.0, 'oos': 83.1, 'safe': 75.7, 'avg': 10.4,
                     'en': 'IV is in the top 5% of its last 1 year, no result near',
                     'gu': 'IV છેલ્લા 1 વર્ષના સૌથી ઉપરના 5% માં, રિઝલ્ટ નજીક નથી'},
    'IV_2X_MOVE_SELL': {'side': 'sell', 'pass': 1, 'small': 1, 'hold': '3-5', 'n': 294, 'days': 168, 'win': 87.4, 'win3': 90.4, 'oos': 97.4, 'safe': 83.3, 'avg': 18.2,
                        'en': 'IV is 2x or more of the actual move of the last 20 days (small sample: 294 trades)',
                        'gu': 'IV છેલ્લા 20 દિવસના ખરેખર મૂવ કરતાં 2 ગણી કે વધુ (નાનો સેમ્પલ: 294 ટ્રેડ)'},
    'IV_DROP_BUY': {'side': 'buy', 'pass': 0, 'hold': '1', 'n': 3186, 'days': 725, 'win': 56.9, 'oos': 52.2, 'safe': 62.9, 'avg': 9.5,
                    'en': 'IV fell 15%+ in one day without a result (premium became cheap)',
                    'gu': 'રિઝલ્ટ વગર એક દિવસમાં IV 15%+ ઘટી (પ્રીમિયમ સસ્તું થયું)'},
    'SECTOR_LAG_BUY': {'side': 'buy', 'pass': 0, 'hold': '1', 'n': 279, 'days': 131, 'win': 52.7, 'oos': 53.2, 'safe': 61.6, 'avg': 5.4,
                       'en': 'Sector IV rose 8%+ but this script\'s IV fell 2%+ (laggard)',
                       'gu': 'સેક્ટરની IV 8%+ વધી પણ આ સ્ક્રિપ્ટની IV 2%+ ઘટી (પાછળ રહી ગયેલ)'},
    'PRE_RESULT_BUY': {'side': 'buy', 'pass': 0, 'hold': '5', 'n': 2682, 'days': 397, 'win': 55.1, 'oos': 55.8, 'safe': 67.0, 'avg': 3.7, 'ivup': 78.1,
                       'en': 'Result in about 6 trading days: IV rose till the day before the result in 78% of cases, but the premium buy won only 55% (theta)',
                       'gu': 'લગભગ 6 ટ્રેડિંગ દિવસમાં રિઝલ્ટ: 78% વાર રિઝલ્ટના આગલા દિવસ સુધી IV વધી, પણ પ્રીમિયમ બાય ફક્ત 55% જીત્યો (થીટા)'},
}
# tested and not useful (shown on the page as a note)
NOT_USEFUL = [
    ['Tithi (Amavasya, Purnima, Ekadashi, Ashtami), Mercury retrograde, Gann dates and 90/180/360-day cycles: same as a normal day (36-45% buy wins)',
     'તિથિ (અમાસ, પૂનમ, એકાદશી, આઠમ), બુધ વક્રી, ગાન તારીખ અને 90/180/360 દિવસ સાયકલ: સામાન્ય દિવસ જેવું જ (36-45% બાય જીત)'],
    ['India VIX up but script IV did not rise: 35-48%', 'ઇન્ડિયા VIX વધ્યો પણ સ્ક્રિપ્ટની IV ન વધી: 35-48%'],
    ['Expiry-week sell 62-74%, sell after result (crush) 63-75%, month-wise seasonality 39-69%: below 70% once gaps are counted',
     'એક્સપાયરી વીકમાં સેલ 62-74%, રિઝલ્ટ પછી સેલ (ક્રશ) 63-75%, મહિના પ્રમાણે સીઝનાલિટી 39-69%: ગેપ ગણતા 70% થી નીચે'],
    ['Buyback: only 30 cases since 2022, too few to test. News and near/far month IV: no history in the data',
     'બાયબેક: 2022 પછી ફક્ત 30 કેસ, ટેસ્ટ માટે ઓછા. ન્યૂઝ અને નિયર/ફાર મંથ IV: ડેટામાં ઇતિહાસ નથી'],
]
BASE = {'sell1': 62.5, 'sell3': 66.2, 'buy1': 37.5}
SEC_NORM = {'AUTO&ANC': 'AUTO', 'AUTO TYRE': 'AUTO', 'OIL&GAS': 'OIL', 'REAL ES.': 'REALTY', 'GAS': 'OIL'}


def load_sectors():
    out = {}
    for name in ('sectors_extra.csv', 'sectors.csv'):   # sectors.csv (from the Excel) wins
        path = os.path.join(ROOT, 'data', name)
        if not os.path.exists(path):
            continue
        with open(path) as f:
            for r in csv.DictReader(f):
                g = (r.get('sector') or '').strip().upper()
                if g and g != 'INDX':
                    out[r['symbol'].strip().upper()] = SEC_NORM.get(g, g)
    return out


def load_buybacks():
    out = {}
    path = os.path.join(ROOT, 'data', 'results_online.csv')
    if os.path.exists(path):
        with open(path) as f:
            for r in csv.DictReader(f):
                p = (r.get('purpose') or '').lower().replace('-', '')
                if 'buyback' in p or 'buy back' in p:
                    try:
                        d = dt.date.fromisoformat(r['date'])
                    except ValueError:
                        continue
                    out.setdefault(r['symbol'].strip().upper(), []).append(d)
    return out


def clean_daily(raw):
    """day -> last IV of the day, skipping readings marked 'L' (no liquid strike near ATM: the IV is
    not real). Also returns True when the latest reading itself was not liquid."""
    bad = {t for t, _k, fl in raw.get('q', []) if fl == 'L'}
    daily, slots = {}, {}
    for ts, v in raw.get('iv', []):
        if ts not in bad and v:
            daily[ts[:10]] = v
            slots.setdefault(ts[:10], {})[ts[11:16]] = v
    pts = raw.get('iv') or []
    return daily, slots, bool(pts and pts[-1][0] in bad)


def clean_next(raw):
    """next-month readings (saved in the last days before expiry) like the IV Dashboard uses them:
    day -> {slot: iv}, leaving out 'L' readings (no liquid strike) and stale far-month quotes
    (more than 2x or less than half the current-month IV at the same time)"""
    nxl = {t for t, v in raw.get('nxq', []) if isinstance(v, list) and len(v) > 1 and v[1] == 'L'}
    ivat = dict((t, v) for t, v in raw.get('iv', []))
    out = {}
    for t, v in raw.get('nx', []):
        if t in nxl or not v or (ivat.get(t) and (v > 2 * ivat[t] or v < 0.5 * ivat[t])):
            continue
        out.setdefault(t[:10], {})[t[11:16]] = v
    return out


def load_ban():
    """today's NSE F&O ban list (written by fetch_news.py)"""
    try:
        with open(os.path.join(ROOT, 'docs', 'data', 'news.json')) as f:
            b = json.load(f).get('ban') or {}
        return set(b.get('syms') or []), b.get('date') or ''
    except (OSError, ValueError):
        return set(), ''


def rng_pct(rows, i):
    """high-low range of day i as % of the previous close (the Excel 'mv' column)"""
    prev = rows[i - 1][4] if i > 0 else rows[i][4]
    return (rows[i][2] - rows[i][3]) / prev * 100 if prev else None


def pct(a, b):
    return (a / b - 1) * 100 if a and b else None


def main():
    now = dt.datetime.now(IST)
    today = now.date()
    iv, px = load_iv(), load_px()
    tdays = trading_days(px, iv, today)
    results = load_results(today)
    sectors, buybacks = load_sectors(), load_buybacks()
    ban, ban_day = load_ban()
    exp = next_expiry(today, tdays)
    dte = sum(1 for d in tdays if today < d <= exp)
    prev_exp = next_expiry(today - dt.timedelta(days=35), tdays)
    # same switch as the IV Dashboard: from the last Friday before the monthly expiry the IV used is the
    # next month (on expiry day the saved main IV already is the next month)
    try:
        off = nse_holidays() if (exp - today).days <= 10 else set()
    except Exception:  # noqa: BLE001
        off = set()
    next_on = today == exp or ((exp - today).days <= 10 and switch_day(exp, off) <= today)
    nx_mon = (exp.replace(day=28) + dt.timedelta(days=5)).strftime('%b').upper()

    base = {}
    for sym in sorted(set(iv) & set(px)):
        if sym in ('INDIAVIX',):
            continue
        data = iv[sym]
        daily, slots, nl_today = clean_daily(data.get('raw') or {})
        days = sorted(daily)
        if len(days) < 30:
            continue
        rows, prov = with_today(px.get(sym) or [], (data.get('raw') or {}).get('px') or [])
        if len(rows) < 25:
            continue
        day = days[-1]
        if (today - dt.date.fromisoformat(day)).days > 7:
            continue
        cur, prv = daily[day], daily[days[-2]]
        # during the day compare with the previous day's reading at the same time (IV normally eases
        # through the day, and the backtest compared like with like: close with close)
        last_slot = max(slots.get(day, {'': 0}))
        prv = slots.get(days[-2], {}).get(last_slot, prv)
        # a 50%+ IV jump in one day with no result near is far more often a bad reading (thin strike,
        # wide bid/ask) than real news: no signal, the page asks to check the data
        series_ok = True
        if next_on:
            nxs = clean_next(data.get('raw') or {})
            prev_nx = nxs.get(days[-2], {})
            if today != exp:
                tnx = nxs.get(day, {})
                if tnx:
                    last_slot = max(tnx)
                    cur = tnx[last_slot]
                else:
                    series_ok = False   # no good next-month reading today: no IV-change signal
            # previous day's next-month IV at the same time: like with like, so the switch is no jump
            prv = prev_nx.get(last_slot) or (prev_nx[max(prev_nx)] if prev_nx else None)
            if prv is None:
                series_ok = False
        doubt = bool(prv and cur / prv >= 1.5)
        # a new expiry series starts between the two readings: the change is a roll, not a signal
        roll = not series_ok or dt.date.fromisoformat(days[-2]) < prev_exp < dt.date.fromisoformat(day)
        rmap = {r[0]: k for k, r in enumerate(rows)}
        k = rmap.get(day)
        rng = rng_pct(rows, k) if k is not None else None
        rs = [rng_pct(rows, j) for j in range(max(1, (k or len(rows) - 1) - 19), (k or len(rows) - 1) + 1)]
        rs = [x for x in rs if x is not None and 0 < x < 50]
        rv = math.sqrt(sum(0.361 * math.log1p(x / 100) ** 2 for x in rs) / len(rs) * 252) * 100 if len(rs) >= 15 else None
        hist = [daily[d] for d in days[-251:-1]]   # the switch keeps 1-year history: IVP compares with past levels
        ivp = 100.0 * sum(1 for h in hist if h < cur) / len(hist) if len(hist) >= 150 else None
        res = results.get(sym, [])
        nxt = [d for d, _ in res if d >= today]
        last = [d for d, _ in res if d < today]
        bb = [d for d in buybacks.get(sym, []) if 0 <= (today - d).days <= 30]
        base[sym] = {'ban': sym in ban, 'nl': nl_today, 'doubt': doubt, 's': sym, 'd': day, 'sec': sectors.get(sym, ''), 'iv': cur, 'prv': prv, 'div': None if roll else pct(cur, prv),
                     'ivp': ivp, 'rv': rv, 'rng': rng, 'prov': prov, 'px': rows[-1][4],
                     'res': nxt[0].isoformat() if nxt else None,
                     'nores': (not nxt or (nxt[0] - today).days > 10) and (not last or (today - last[-1]).days >= 3),
                     'resd': sum(1 for d in tdays if today < d <= nxt[0]) if nxt else None,
                     'bb': bb[-1].isoformat() if bb else None}

    # sector median IV change of the other scripts
    by_sec = {}
    for r in base.values():
        if r['sec'] and r['div'] is not None and not r['ban']:
            by_sec.setdefault(r['sec'], []).append((r['s'], r['div']))

    def sec_med(r):
        o = sorted(v for s, v in by_sec.get(r['sec'], []) if s != r['s'])
        if len(o) < 3:
            return None
        m = len(o) // 2
        return o[m] if len(o) % 2 else (o[m - 1] + o[m]) / 2

    expiry_week = False   # signals stay on near expiry: they use the next-month IV, like the backtest data
    latest = max((r['d'] for r in base.values()), default='')
    out = []
    for r in base.values():
        sig = []
        smed = sec_med(r)
        exp_move = r['iv'] / math.sqrt(252) * 1.66   # expected daily high-low range from IV, %
        fresh = r['d'] == latest and not r['doubt']   # no fresh good reading today: no IV signal
        if not expiry_week and r['nores'] and fresh:
            if r['div'] is not None and r['div'] >= 15 and r['rng'] is not None and r['rng'] < 1.2 * exp_move:
                sig.append(['TRAP_SELL', ['IV %.1f → %.1f (%+.0f%%), range %.1f%% vs IV-implied %.1f%%' % (r['prv'], r['iv'], r['div'], r['rng'], exp_move),
                                          'IV %.1f → %.1f (%+.0f%%), રેન્જ %.1f%% સામે IV નો અંદાજ %.1f%%' % (r['prv'], r['iv'], r['div'], r['rng'], exp_move)]])
            if r['ivp'] is not None and r['ivp'] >= 95:
                sig.append(['IV_TOP5_SELL', ['IV %.1f is above %.0f%% of the last year' % (r['iv'], r['ivp']),
                                             'IV %.1f છેલ્લા વર્ષના %.0f%% કરતાં વધારે' % (r['iv'], r['ivp'])]])
            if r['rv'] and r['iv'] >= 2 * r['rv']:
                sig.append(['IV_2X_MOVE_SELL', ['IV %.1f vs actual 20-day move %.1f (%.1fx)' % (r['iv'], r['rv'], r['iv'] / r['rv']),
                                                'IV %.1f સામે 20 દિવસનો ખરેખર મૂવ %.1f (%.1f ગણી)' % (r['iv'], r['rv'], r['iv'] / r['rv'])]])
            if r['div'] is not None and r['div'] <= -15:
                sig.append(['IV_DROP_BUY', ['IV %.1f → %.1f (%+.0f%%)' % (r['prv'], r['iv'], r['div']),
                                            'IV %.1f → %.1f (%+.0f%%)' % (r['prv'], r['iv'], r['div'])]])
            if smed is not None and smed >= 8 and r['div'] is not None and r['div'] <= -2:
                sig.append(['SECTOR_LAG_BUY', ['%s IV %+.0f%%, this script %+.0f%%' % (r['sec'], smed, r['div']),
                                               '%s IV %+.0f%%, આ સ્ક્રિપ્ટ %+.0f%%' % (r['sec'], smed, r['div'])]])
        if not expiry_week and fresh and r['resd'] in (5, 6, 7):
            sig.append(['PRE_RESULT_BUY', ['Result %s (%d trading days)' % (r['res'], r['resd']),
                                           'રિઝલ્ટ %s (%d ટ્રેડિંગ દિવસ)' % (r['res'], r['resd'])]])
        if r['doubt'] and not r['ban'] and r['nores']:
            sig = [['DOUBT', ['IV %.1f → %.1f (%+.0f%%) in one day: likely a bad reading, check the option chain' % (r['prv'], r['iv'], r['div'] or 0),
                              'IV એક દિવસમાં %.1f → %.1f (%+.0f%%): ખોટું રીડિંગ હોઈ શકે, ઓપ્શન ચેઇન ચેક કરો' % (r['prv'], r['iv'], r['div'] or 0)]]]
        if not sig and not r['ban']:
            continue
        if r['ban']:   # F&O ban: premiums and IV are distorted, so no signal is given
            sig = [['BAN', ['In F&O ban period: IV is distorted, signal off', 'F&O બેન પિરિયડમાં: IV સાચી નથી, સિગ્નલ બંધ']]]
        out.append({'ban': 1 if r['ban'] else 0, 'nl': 1 if r['nl'] else 0, 'doubt': 1 if r['doubt'] else 0,'s': r['s'], 'd': r['d'], 'sec': r['sec'], 'px': r['px'], 'iv': r['iv'], 'prv': r['prv'],
                    'div': round(r['div'], 1) if r['div'] is not None else None,
                    'ivp': round(r['ivp']) if r['ivp'] is not None else None, 'rv': round(r['rv'], 1) if r['rv'] else None,
                    'rng': round(r['rng'], 2) if r['rng'] is not None else None, 'smed': round(smed, 1) if smed is not None else None,
                    'res': r['res'], 'bb': r['bb'], 'prov': 1 if r['prov'] else 0, 'sig': sig})
    out.sort(key=lambda x: (x['ban'] or x['doubt'], -sum(STATS.get(k, {}).get('pass', 0) for k, _ in x['sig']), x['s']))
    dump('signals.json', {'updated': now.strftime('%Y-%m-%d %H:%M'), 'asof': max((r['d'] for r in base.values()), default=''),
                          'expiry': exp.isoformat(), 'dte': dte, 'expiry_week': expiry_week, 'next_month': nx_mon if next_on else None,
                          'stats': STATS, 'base': BASE, 'ban': sorted(ban), 'ban_day': ban_day, 'not_useful': NOT_USEFUL, 'rows': out})
    print('signals: %d scripts (%d with a 70%%+ sell signal), expiry week %s' %
          (len(out), sum(1 for x in out if any(STATS.get(k, {}).get('pass') for k, _ in x['sig'])), expiry_week))


if __name__ == '__main__':
    main()
