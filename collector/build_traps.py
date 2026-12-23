"""Trap alerts for every NSE F&O script -> docs/data/traps.json

Runs after every IV collection (hourly) and after the daily price download.
Inputs: docs/data/px/*.json (daily OHLC), docs/data/sym/*.json (hourly IV and spot),
        result dates (same files as the Results page).
Rules are in alerts_lib.py. Alerts are warnings, not buy or sell advice.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alerts_lib import alert, atr, candle_traps, intraday_traps, iv_traps, pct  # noqa: E402
from build_analytics import DATA, IST, dump, load_iv, load_px, load_results, next_expiry, rescale, split_factor  # noqa: E402


def trading_days(px, iv, today):
    base = px.get('NIFTY') or []
    tdays = sorted({dt.date.fromisoformat(r[0]) for r in base} |
                   {dt.date.fromisoformat(d) for d in (iv.get('NIFTY') or {}).get('daily', {})})
    d = (tdays[-1] if tdays else today) + dt.timedelta(days=1)
    while d <= today + dt.timedelta(days=60):
        if d.weekday() < 5:
            tdays.append(d)
        d += dt.timedelta(days=1)
    return tdays


def with_today(rows, spot_pts):
    """add a provisional candle for a day that has hourly prices but no daily candle yet"""
    if not spot_pts:
        return rows, False
    by_day = {}
    for ts, p in spot_pts:
        by_day.setdefault(ts[:10], []).append((ts[11:], p))
    last = max(by_day)
    if rows and last <= rows[-1][0]:
        return rows, False
    pts = [p for _, p in sorted(by_day[last])]
    f = split_factor(rows[-1][4], pts[0]) if rows else 1     # split / bonus today: older candles in new shares
    if f != 1:
        rows = [rescale(r, f) for r in rows]
    return rows + [[last, pts[0], max(pts), min(pts), pts[-1], 0]], True


def main():
    now = dt.datetime.now(IST)
    today = now.date()
    iv, px = load_iv(), load_px()
    tdays = trading_days(px, iv, today)
    results = load_results(today)
    exp = next_expiry(today, tdays)
    dte = sum(1 for d in tdays if today < d <= exp)   # trading days left
    out_rows, asof = [], ''
    for sym in sorted(set(px) | set(iv)):
        if sym == 'INDIAVIX':
            continue
        data = iv.get(sym) or {}
        raw = data.get('raw') or {}
        spot_pts = raw.get('px') or []
        rows, prov = with_today(px.get(sym) or [], spot_pts)
        if len(rows) < 25 or (today - dt.date.fromisoformat(rows[-1][0])).days > 10:
            continue
        day = rows[-1][0]
        asof = max(asof, day)
        alerts = candle_traps(rows)
        if prov:
            for a in alerts:   # volume is unknown until the daily candle arrives
                a['prov'] = 1
        a14 = atr(rows)
        today_pts = sorted((ts[11:], p) for ts, p in spot_pts if ts[:10] == day)
        alerts += intraday_traps(today_pts, a14)
        # IV
        daily = data.get('daily') or {}
        ivdays = sorted(daily)
        iv_now = iv_prev = iv_930 = ivp = None
        if ivdays and ivdays[-1] == day:
            iv_now = daily[day]
            iv_prev = daily[ivdays[-2]] if len(ivdays) > 1 else None
            iv_930 = (data.get('am') or {}).get(day)
            if iv_930 and iv_prev and iv_930 < 0.5 * iv_prev:   # bad 9:30 reading
                iv_930 = None
            hist = [daily[d] for d in ivdays[-252:]]
            if len(hist) > 20:
                ivp = 100.0 * sum(1 for h in hist[:-1] if h < iv_now) / (len(hist) - 1)
        chg = pct(rows[-1][4], rows[-2][4])
        atr_pct = a14 / rows[-1][4] * 100 if a14 else None
        nxt = [d for d, _ in results.get(sym, []) if d >= today]
        res_days = (nxt[0] - today).days if nxt else None
        alerts += iv_traps(iv_now, iv_prev, iv_930 if iv_930 != iv_now else None, ivp, chg, atr_pct,
                           res_days, bool(nxt and nxt[0] <= exp), dte)
        if not alerts:
            continue
        out_rows.append({'s': sym, 'd': day, 'px': rows[-1][4], 'chg': round(chg, 2) if chg is not None else None,
                         'iv': iv_now, 'ivp': round(ivp) if ivp is not None else None, 'res': nxt[0].isoformat() if nxt else None,
                         'lvl': max(a['lvl'] for a in alerts), 'alerts': alerts})

    # market-wide
    market = []
    vix = (iv.get('INDIAVIX') or {}).get('raw', {}).get('iv') or []
    if vix:
        last_day = vix[-1][0][:10]
        prev = [v for t, v in vix if t[:10] < last_day]
        cur = vix[-1][1]
        if prev and cur >= prev[-1] * 1.08:
            market.append(alert('VIX_JUMP', 3 if cur >= 16 else 2, ['India VIX up %.1f → %.1f (%+.0f%%)' % (prev[-1], cur, (cur / prev[-1] - 1) * 100),
                                                 'ઇન્ડિયા VIX %.1f થી %.1f (%+.0f%%)' % (prev[-1], cur, (cur / prev[-1] - 1) * 100)],
                                ['Fear is rising across the market. Reduce naked option selling and size; keep hedges.',
                                 'આખા માર્કેટમાં ડર વધી રહ્યો છે. નેકેડ ઓપ્શન સેલિંગ અને સાઇઝ ઘટાડો, હેજ રાખો.']))
        if cur >= 20:
            market.append(alert('VIX_HIGH', 2, ['India VIX is %.1f (above 20)' % cur, 'ઇન્ડિયા VIX %.1f (20 થી ઉપર)' % cur],
                                ['Daily swings are bigger than usual. Use wider stop-losses or smaller size.',
                                 'રોજના મૂવ સામાન્ય કરતાં મોટા છે. સ્ટોપલોસ પહોળો અથવા સાઇઝ નાની રાખો.']))
    if dte <= 1:
        market.append(alert('EXPIRY_NEAR', 2, ['Monthly expiry %s (%s)' % (exp.isoformat(), 'today' if dte == 0 else 'tomorrow'),
                                               'મંથલી એક્સપાયરી %s (%s)' % (exp.isoformat(), 'આજે' if dte == 0 else 'કાલે')],
                            ['Gamma risk: ATM premiums swing fast. Sellers keep strict stops; buyers lose fast to theta.',
                             'ગામા રિસ્ક: ATM પ્રીમિયમ ઝડપથી હાલે. સેલર કડક સ્ટોપલોસ રાખે, બાયરનું પ્રીમિયમ ઝડપથી ઘટે.']))
    # how many scripts show the same trap: a market-wide trap
    bull = sum(1 for r in out_rows if any(a['k'] in ('BULL_TRAP', 'GAP_UP_TRAP', 'INTRADAY_BULL_TRAP') for a in r['alerts']))
    bear = sum(1 for r in out_rows if any(a['k'] in ('BEAR_TRAP', 'GAP_DOWN_TRAP', 'INTRADAY_BEAR_TRAP') for a in r['alerts']))
    for n, k, en, gu in ((bull, 'MANY_BULL_TRAPS', 'buyers trapped (failed rallies)', 'ખરીદનારા ફસાયા (ઉછાળો ટક્યો નહીં)'),
                         (bear, 'MANY_BEAR_TRAPS', 'sellers trapped (failed falls)', 'વેચનારા ફસાયા (ઘટાડો ટક્યો નહીં)')):
        if n >= 20:
            market.append(alert(k, 2, ['%d scripts show %s today' % (n, en), 'આજે %d સ્ક્રિપ્ટમાં %s' % (n, gu)],
                                ['A market-wide reversal is underway. Avoid trading in the direction of the morning move.',
                                 'આખા માર્કેટમાં રિવર્સલ છે. સવારના મૂવની દિશામાં ટ્રેડ કરવાનું ટાળો.']))
    out_rows.sort(key=lambda r: (-r['lvl'], -len(r['alerts']), r['s']))
    dump('traps.json', {'updated': now.strftime('%Y-%m-%d %H:%M'), 'asof': asof, 'expiry': exp.isoformat(), 'dte': dte,
                        'market': market, 'rows': out_rows})
    print('traps: %d scripts with alerts, %d market alerts, as of %s' % (len(out_rows), len(market), asof))


if __name__ == '__main__':
    main()
