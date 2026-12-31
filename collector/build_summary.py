"""Build docs/data/latest.json (the main table of the website) from the per-script files."""
import csv, datetime as dt, glob, json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WINDOW = 90          # Min / Avg / Max over the 9:30 / 3:25 readings of the last 90 trading days (also 30)
EXCEL_SLOTS = ('09:30', '15:25')
WINDOWS = (30, 60, 90, 120, 252)   # 252 trading days = 1 year (same year as IVP / IV Rank)
# Sector page: IV high / low over these periods (days back), all days and only days within 15 days of expiry
IV_PERIODS = (('1M', 31), ('3M', 92), ('6M', 183), ('1Y', 366), ('3Y', 1096), ('5Y', 1827), ('10Y', 3653), ('ALL', 100000))
EXP_DAYS = 15


def monthly_expiry(y, m):
    """NSE monthly F&O expiry: last Thursday of the month, last Tuesday from September 2025
    (holiday shifts of a day are ignored: only used to mark the 15 days before expiry)"""
    wd = 3 if (y, m) < (2025, 9) else 1
    d = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    while d.weekday() != wd:
        d -= dt.timedelta(days=1)
    return d


def days_to_expiry(day):
    e = monthly_expiry(day.year, day.month)
    if e < day:
        e = monthly_expiry(day.year + (day.month == 12), day.month % 12 + 1)
    return (e - day).days


MON = 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()
FIXED_OFF = {(1, 26), (5, 1), (8, 15), (10, 2), (12, 25)}   # NSE is always shut on these days


def nse_holidays():
    """NSE trading holidays (FIXED_OFF days plus NSE's holiday list when it can be read)"""
    try:
        from strategy_calls import holidays
        return set(holidays(dt.datetime.now(IST)))
    except Exception:  # noqa: BLE001
        return set()


def switch_day(expiry, off):
    """day the main IV moves to the next month: the last Friday before the monthly expiry; when
    that Friday is a holiday, the trading day before it (Thursday, ...)."""
    d = expiry - dt.timedelta(days=1)
    while d.weekday() != 4:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5 or d in off or (d.month, d.day) in FIXED_OFF:
        d -= dt.timedelta(days=1)
    return d


def month_of(e):
    return MON[e.month - 1]


def iv_ranges(good, today):
    """{period: [high, low, high in expiry 15 days, low in expiry 15 days]} of the good IV readings"""
    out, cache = {}, {}
    for name, n in IV_PERIODS:
        frm = (today - dt.timedelta(days=n)).isoformat()
        a = [v for t, v in good if t[:10] >= frm]
        e = []
        for t, v in good:
            if t[:10] >= frm:
                d = t[:10]
                if d not in cache:
                    cache[d] = days_to_expiry(dt.date.fromisoformat(d)) <= EXP_DAYS
                if cache[d]:
                    e.append(v)
        out[name] = [max(a) if a else None, min(a) if a else None, max(e) if e else None, min(e) if e else None]
    return out
MOVE_DAYS = (2, 5, 10, 120)   # Excel MOVE columns: average daily movement % of the last N trading days
SPIKE_HI, SPIKE_LO = 2.2, 0.45  # a reading this far from its neighbours is a typing / feed slip (311 for 31.1)


def spikes(vals):
    """Indexes of readings that are more than 2.2x or less than 0.45x the median of the 5 readings
    on each side. Those are left out of Min / Avg / Max / IVP / IV Rank (the stored data is not changed)."""
    bad = set()
    for i, v in enumerate(vals):
        nb = sorted(vals[max(0, i - 5):i] + vals[i + 1:i + 6])
        if len(nb) < 4:
            continue
        med = nb[len(nb) // 2]
        if med > 0 and (v > SPIKE_HI * med or v < SPIKE_LO * med):
            bad.add(i)
    return bad


def prev_close_px(sym, day):
    """Last daily close before `day` from the saved daily OHLC (docs/data/px), or None."""
    path = os.path.join(ROOT, 'docs', 'data', 'px', re.sub(r'[^A-Z0-9_-]', '_', sym) + '.json')
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            d = [r for r in json.load(f).get('d', []) if r[4] and str(r[0])[:10] < day]
    except Exception:
        return None
    return d[-1][4] if d else None


def moves_from_px(sym):
    """Average daily True Range % over the last 2 / 5 / 10 / 120 trading days, from the daily
    OHLC that fetch_prices.py saves (same True Range % as the Movement page). None without prices."""
    path = os.path.join(ROOT, 'docs', 'data', 'px', re.sub(r'[^A-Z0-9_-]', '_', sym) + '.json')
    if not os.path.exists(path):
        return None
    with open(path) as f:
        d = [r for r in json.load(f).get('d', []) if r[4]]
    if len(d) < 3:
        return None
    try:
        from build_analytics import true_range
    except Exception:
        return None
    tail = d[-(max(MOVE_DAYS) + 1):]
    tr = [true_range(r[2], r[3], r[4], tail[i - 1][4] if i else None) for i, r in enumerate(tail)][1:]
    tr = [x for x in tr if x is not None]
    return [round(sum(tr[-n:]) / len(tr[-n:]), 2) if len(tr) >= min(n, 2) else '' for n in MOVE_DAYS]


def read_csv(name):
    path = os.path.join(ROOT, 'data', name)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return {r['symbol']: r for r in csv.DictReader(f)}


def main():
    today = dt.datetime.now(IST).date()
    results, moves = read_csv('results.csv'), read_csv('moves.csv')
    sectors = {**read_csv('sectors_extra.csv'), **read_csv('sectors.csv')}   # the Excel sector wins
    segments = read_csv('../docs/segments.csv')   # IV page grouping (the page also reads it directly): segment (indices first, PSU / private bank ...) and peer order
    # next result date: NSE, BSE, live watch and your data/results.csv (your date wins)
    try:
        from build_analytics import load_results
        all_res = load_results(today)
    except Exception as e:      # never let this stop the IV table
        print('summary: result dates only from results.csv', type(e).__name__)
        all_res = {}
    rows, last_ts = [], ''
    roll_cache, off = {}, None

    def roll_for(day_s):
        """(main IV is the next month on this day: True / False / None on expiry day, this month, next month) for a 'YYYY-MM-DD' day"""
        nonlocal off
        if day_s not in roll_cache:
            day = dt.date.fromisoformat(day_s)
            e = monthly_expiry(day.year, day.month)
            if e < day:
                e = monthly_expiry(day.year + (day.month == 12), day.month % 12 + 1)
            if off is None and (e - day).days <= 10:
                off = nse_holidays()
            nxm = MON[e.month % 12]
            if day == e:     # expiry day: the main IV is already the next month (fetch_iv)
                roll_cache[day_s] = (None, nxm, nxm)
            else:
                on = (e - day).days <= 10 and switch_day(e, off or set()) <= day
                roll_cache[day_s] = (on, month_of(e), nxm)
        return roll_cache[day_s]
    try:
        from build_analytics import in_fo
        use = in_fo()
    except Exception as e:      # never let this stop the IV table
        print('summary: F&O list not read', type(e).__name__)
        use = lambda s: True
    ivday = {}   # sym -> today's IV numbers for live.json
    for path in sorted(glob.glob(os.path.join(ROOT, 'docs', 'data', 'sym', '*.json'))):
        with open(path) as f:
            d = json.load(f)
        iv = d['iv']
        if not iv:
            continue
        sym = d['symbol']
        if not use(sym):
            continue  # left F&O: historical data, only in the sheets
        last_day = iv[-1][0][:10]
        if (today - dt.date.fromisoformat(last_day)).days > 30:
            continue  # no IV for a month
        last_ts = max(last_ts, iv[-1][0])
        # which strike each reading came from: A = ATM, F = nearby liquid strike, L = nothing liquid
        qf = {t: (k, fl) for t, k, fl in d.get('q', [])}
        bad = set(spikes([v for _, v in iv])) | {i for i, (t, _) in enumerate(iv) if qf.get(t, (0, ''))[1] == 'L'}
        good = [(t, v) for i, (t, v) in enumerate(iv) if i not in bad or i == len(iv) - 1]
        slot_rd = [(t, v) for t, v in good if t[11:] in EXCEL_SLOTS]
        days = sorted({t[:10] for t, _ in slot_rd})
        base = [v for t, v in slot_rd if t[:10] >= days[-min(WINDOW, len(days))]] if days else []
        b30 = [v for t, v in slot_rd if t[:10] >= days[-min(30, len(days))]] if days else []
        # the page can switch 30 / 60 / 90 / 120 days and 1 year (252 trading days): [min, avg, max] for each
        wins = {}
        for w in WINDOWS:
            bw = [v for t, v in slot_rd if t[:10] >= days[-min(w, len(days))]] if days else []
            wins[str(w)] = [min(bw), round(sum(bw) / len(bw), 2), max(bw)] if bw else [None, None, None]
        day = {t[11:]: v for t, v in iv if t[:10] == last_day}
        prev_days = sorted({t[:10] for t, _ in iv if t[:10] < last_day})
        prev_close = None
        # readings that are not slips and not 'L' (no liquid strike): Change, IVP and IV Rank use only these
        clean = [(t, v) for i, (t, v) in enumerate(iv) if i not in bad]
        if prev_days:
            pv = [v for t, v in clean if t[:10] == prev_days[-1]] or [v for t, v in iv if t[:10] == prev_days[-1]]
            prev_close = pv[-1]
        tv = [v for t, v in clean if t[:10] == last_day]
        ivg = tv[-1] if tv else iv[-1][1]   # every reading today was bad: the last one (the ⚠ below flags a big move)
        # next-month readings left out: no liquid strike near ATM ('L', the IV is not real), or more than 2x /
        # less than half the current-month IV at the same time (a stale far-month quote)
        nxl = {t for t, v in d.get('nxq', []) if isinstance(v, list) and len(v) > 1 and v[1] == 'L'}
        ivat = dict(iv)
        # (from the switch day to expiry the current month is about to expire and its IV jumps: no 2x check)
        nxok = [(t, v) for t, v in d.get('nx', []) if t not in nxl and v and
                (roll_for(t[:10])[0] or not (ivat.get(t) and (v > 2 * ivat[t] or v < 0.5 * ivat[t])))]
        nx = [v for t, v in nxok if t[:10] == last_day]
        # next month IV of the most traded strike (beside the ATM one): [iv, strike] of today's last reading
        nxv = [v for t, v in d.get('nxv', []) if t[:10] == last_day and isinstance(v, list)]
        # previous trading day's last next-month IV (Next Month IV: previous day / today / difference)
        nxprev = [v for t, v in nxok if prev_days and t[:10] == prev_days[-1]]
        # from the last Friday before the monthly expiry (Thursday when that Friday is a holiday) the main
        # IV is the next month: today's readings, Prev day and Change come from the saved next-month IV,
        # so the switch does not show as an IV jump. Without next-month readings today the current month stays.
        roll, mon, nx_mon = roll_for(last_day)
        qd = {t[11:]: [k, fl] for t, (k, fl) in qf.items() if t[:10] == last_day and fl != 'A'}
        q_now = qf.get(iv[-1][0], (None, ''))
        iv_now, t_now = iv[-1][1], iv[-1][0]
        if roll:
            # every one of today's next-month readings is shown (the expiring month's IV is not: a day or two
            # before expiry it is thin and jumps, KAYNES 74 against 29 on 28-12-2026). Readings with no liquid
            # strike ('L') get the ! mark and are not used for Change / IVP; with none at all the IV is blank.
            nxqf = {t: v for t, v in d.get('nxq', []) if isinstance(v, list) and len(v) > 1}
            good_t = {t for t, _ in nxok}
            nxt_all = [(t, v) for t, v in d.get('nx', []) if t[:10] == last_day and v]
            day = {t[11:]: v for t, v in nxt_all}
            qd = {t[11:]: list(nxqf[t]) for t, _ in nxt_all if t in nxqf and nxqf[t][1] != 'A'}
            for t, _ in nxt_all:
                if t not in good_t:
                    qd[t[11:]] = [(nxqf.get(t) or [None])[0], 'L']
            if nxt_all:
                t_now, iv_now = nxt_all[-1]
                q_now = tuple(qd.get(t_now[11:]) or nxqf.get(t_now) or (None, 'A'))
            else:
                iv_now, q_now = None, (None, '')
            nxg = [v for t, v in nxt_all if t in good_t]
            ivg = nxg[-1] if nxg else None
            mon = nx_mon
            prev_close = nxprev[-1] if nxprev else None   # yesterday's next-month IV: like with like
        else:
            if roll is None and nxprev:
                prev_close = nxprev[-1]   # expiry day: yesterday's next-month IV is this month's IV
            roll = False
        # IVP / IV Rank over the last 1 year (252 trading days, one closing reading per day)
        daily = {}
        for t, v in good:
            daily[t[:10]] = v
        if roll:
            if ivg:
                daily[last_day] = ivg
            else:
                daily.pop(last_day, None)
        yr = [daily[k] for k in sorted(daily)[-252:]]
        cur = ivg
        if cur is None:
            yr = []
        ivp = round(100.0 * sum(1 for x in yr[:-1] if x < cur) / max(1, len(yr) - 1), 1) if len(yr) > 20 else None
        lo, hi = (min(yr), max(yr)) if yr else (None, None)
        ivrank = round(100.0 * (cur - lo) / (hi - lo), 1) if yr and hi > lo else None
        # next result date; without one, the latest past result (an empty Excel cell gave 1899-12-30: skipped)
        known = [d for d, _ in all_res.get(sym, [])]
        try:
            xd = dt.date.fromisoformat((results.get(sym) or {}).get('result_date') or '')
            if xd.year >= 2000:
                known.append(xd)
        except ValueError:
            pass
        nxt = sorted(d for d in known if d >= today)
        res = (nxt[0] if nxt else max(known)).isoformat() if known else ''
        dor = (dt.date.fromisoformat(res) - today).days if res else None
        # a 50 %+ IV move in a day with no result near is far more often a bad reading than news (as on IV Signals)
        dbt = 1 if ivg and prev_close and (ivg / prev_close >= 1.5 or ivg / prev_close <= 1 / 1.5) and not (dor is not None and -3 <= dor <= 7) else 0
        m = moves.get(sym) or {}
        mv = moves_from_px(sym) or [m.get('move_%d' % n, '') for n in MOVE_DAYS]
        st_today = {t[11:]: v for t, v in d.get('st', []) if t[:10] == last_day}
        st_prev = [v for t, v in d.get('st', []) if t[:10] < last_day]
        px_today = {t[11:]: v for t, v in d.get('px', []) if t[:10] == last_day}
        # previous trading day's last price (spot saved with each IV reading, else the daily close), for Price %
        px_prev = [v for t, v in d.get('px', []) if t[:10] < last_day]
        pxp = px_prev[-1] if px_prev else prev_close_px(sym, last_day)
        if pxp and px_today:      # split / bonus today: yesterday's price in new shares
            from build_analytics import split_factor
            pxp = round(pxp / split_factor(pxp, px_today[min(px_today)]), 2)
        rows.append({
            's': sym, 'sec': ((sectors.get(sym) or {}).get('sector') or '').strip(),
            'seg': (segments.get(sym) or {}).get('segment') or ((sectors.get(sym) or {}).get('sector') or '').strip(),
            'ord': int((segments.get(sym) or {}).get('order') or 9999),
            'iv': iv_now, 'ivg': ivg, 'mon': mon, 'roll': 1 if roll else 0, 'dbt': dbt, 'nx': nx[-1] if nx else None, 'nxp': nxprev[-1] if nxprev else None,
            'nxv': nxv[-1][0] if nxv else None, 'nxvk': nxv[-1][1] if nxv else None, 't': t_now, 'day': day, 'prev': prev_close,
            'min': min(base) if base else None, 'avg': round(sum(base) / len(base), 2) if base else None,
            'max': max(base) if base else None, 'n': len(iv),
            'res': res, 'dor': dor,
            'ivp': ivp, 'ivrk': ivrank, 'lo1y': lo, 'hi1y': hi,
            'st': st_today, 'stp': st_prev[-1] if st_prev else None, 'px': px_today, 'pxp': pxp,
            'mv': mv, 'skip': len(bad),
            'q': q_now[1], 'qk': q_now[0], 'qd': qd,
            'min30': min(b30) if b30 else None, 'avg30': round(sum(b30) / len(b30), 2) if b30 else None,
            'max30': max(b30) if b30 else None, 'w': wins,
        })
        gd = [v for t, v in good if t[:10] == last_day]
        cp = [v for t, v in d.get('cp', []) if t[:10] == last_day]
        ivday[sym] = {'day': last_day, 'iv': iv[-1][1], 'ivh': max(gd) if gd else None, 'ivl': min(gd) if gd else None,
                      'iva': round(sum(gd) / len(gd), 2) if gd else None, 'n': len(gd),
                      'ce': cp[-1][0] if cp else None, 'pe': cp[-1][1] if cp else None,
                      'ivr': iv_ranges(good, today)}
    # coming NSE holidays, for the page's "Upcoming result" (up to the next trading day)
    hol = sorted(d.isoformat() for d in (off or nse_holidays()) if d >= today)
    out = {'updated': last_ts, 'rows': rows, 'off': hol}
    with open(os.path.join(ROOT, 'docs', 'data', 'latest.json'), 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    print('summary rows', len(rows), 'last', last_ts)
    try:
        build_live(ivday, sectors)
    except Exception as e:      # never let this stop the IV table
        print('live.json failed:', repr(e))


def build_live(ivday, sectors):
    """docs/data/live.json: today's live price move of every script (from the IV run's quotes) with its
    IV numbers, and the sector averages, so the Movement and Sector pages are live during the day."""
    from build_analytics import true_range, load_sectors, SPLIT_CHG
    path = os.path.join(ROOT, 'docs', 'data', 'live_ohlc.json')
    if not os.path.exists(path):
        return
    with open(path) as f:
        lo = json.load(f)
    day = lo['t'][:10]
    secmap = load_sectors()
    rows, per = [], {}
    for s, (o, h, l, c, pc) in lo['q'].items():
        if not (h and l and c):
            continue
        chg = round((c / pc - 1) * 100, 2) if pc else None
        if chg is not None and abs(chg) >= SPLIT_CHG:
            chg = None
        rng = true_range(h, l, c, pc)
        x = ivday.get(s) or {}
        if x.get('day') != day:
            x = {'ivr': x.get('ivr')}   # today's IV not saved yet: keep only the period high / low
        sec = secmap.get(s, 'OTHER')
        rows.append({'s': s, 'sec': sec, 'o': o, 'h': h, 'l': l, 'c': c, 'pc': pc, 'chg': chg,
                     'rng': round(rng, 2) if rng is not None else None,
                     **{k: x.get(k) for k in ('iv', 'ivh', 'ivl', 'iva', 'n', 'ce', 'pe', 'ivr')}})
        if s == 'INDIAVIX' or rng is None:
            continue
        for g in [sec] + ([] if sec == 'INDX' else ['ALL']):
            per.setdefault(g, []).append((s, rng, chg))
    secs = {}
    for g, lst in per.items():
        ch = [x[2] for x in lst if x[2] is not None]
        secs[g] = {'cnt': len(lst), 'rng': round(sum(x[1] for x in lst) / len(lst), 2),
                   'ac': round(sum(abs(c) for c in ch) / len(ch), 2) if ch else None,
                   'chg': round(sum(ch) / len(ch), 2) if ch else None,
                   'up': sum(c > 0 for c in ch), 'dn': sum(c < 0 for c in ch),
                   'm': [[x[0], round(x[1], 2), x[2]] for x in lst]}
    with open(os.path.join(ROOT, 'docs', 'data', 'live.json'), 'w') as f:
        json.dump({'t': lo['t'], 'rows': rows, 'sec': secs}, f, separators=(',', ':'))
    print('live rows', len(rows), 'sectors', len(secs), 'at', lo['t'])


if __name__ == '__main__':
    main()
