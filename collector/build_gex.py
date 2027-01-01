"""GEX (gamma exposure) and VEX (vega exposure) of every script, for the GEX / VEX page.

Reads the option chain snapshot (docs/data/oi.json + docs/data/chain/<SCRIPT>.json, made by
oi_snapshot.py at every IV slot) and writes docs/data/gex.json.

  gamma exposure of an option = gamma x OI x spot^2 x 1 %   -> rupees of delta to hedge when price moves 1 %
  vega exposure of an option  = vega x OI                   -> rupees gained / lost when IV moves 1 point

NSE does not publish who holds the positions. Net GEX / VEX uses the usual assumption (dealers are
long calls and short puts: call = plus, put = minus), so the sign is an estimate.
The biggest gamma strike uses call + put together and does not depend on that assumption.
"""
import datetime as dt
import json
import math
import os

from oi_snapshot import CHAIN_DIR, DATA, read, safe

CR = 1e7
YEAR = 365 * 86400.0
MIN_T = 3600 / YEAR      # one hour: gamma has no limit at the moment of expiry
MIN_IV = 3               # strikes with an IV needed before a script is shown
MAX_BASIS = 0.03         # a futures price further than this from spot is an old trade: spot is used


def greeks(fwd, k, iv, t):
    """Black-76 gamma (per rupee) and vega (per 1 IV point) of one share; the same for call and put."""
    sd = iv / 100.0 * math.sqrt(t)
    d1 = math.log(fwd / k) / sd + sd / 2
    pdf = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    return pdf / (fwd * sd), fwd * pdf * math.sqrt(t) / 100.0


def price(side, fwd, k, iv, t):
    """Black-76 price of a call ('c') or put ('p')"""
    sd = iv / 100.0 * math.sqrt(t)
    d1 = math.log(fwd / k) / sd + sd / 2
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    call = fwd * n(d1) - k * n(d1 - sd)
    return call if side == 'c' else call - fwd + k


def price_iv(side, ltp, fwd, k, t):
    """IV that gives this option price (bisection); None when no IV from 1 to 300 does"""
    lo, hi = 1.0, 300.0
    if not price(side, fwd, k, lo, t) < ltp < price(side, fwd, k, hi, t):
        return None
    for _ in range(40):
        mid = (lo + hi) / 2
        if price(side, fwd, k, mid, t) < ltp:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def strike_iv(row, fwd, t):
    """IV of a strike: the out-of-the-money side first (it trades more), else the other side.
    Angel's greeks give an IV for only a few strikes early in a new expiry (01-01-2027: 42 of 193
    scripts had 5), so a strike without one takes it from its own price when it traded today."""
    for side in (('c', 'p') if row['k'] >= fwd else ('p', 'c')):
        x = row.get(side) or {}
        iv = x.get('iv')
        otm = (side == 'c') == (row['k'] >= fwd)     # in the money, a slightly old price gives a very wrong IV
        if not (iv and 1 < iv < 300):
            iv = price_iv(side, x['l'], fwd, row['k'], t) if otm and x.get('l') and x.get('v') else None
        if iv:
            return iv
    return None


def drop_odd(ivs):
    """leave out IVs more than double or less than half the script's middle IV (an old trade or a bad reading)"""
    have = sorted(v for v in ivs if v)
    mid = have[len(have) // 2] if have else 0
    return [v if v and mid / 2 <= v <= mid * 2 else None for v in ivs]


def fill(ks, ivs):
    """strikes without an IV take it from their neighbours (straight line; the end value outside)"""
    have = [(k, v) for k, v in zip(ks, ivs) if v]
    out = []
    for k, v in zip(ks, ivs):
        if not v:
            lo = [x for x in have if x[0] < k]
            hi = [x for x in have if x[0] > k]
            if lo and hi:
                (a, x), (b, y) = lo[-1], hi[0]
                v = x + (y - x) * (k - a) / (b - a)
            else:
                v = lo[-1][1] if lo else hi[0][1]
        out.append(v)
    return out


def script(d):
    """exposures of one chain file, in crore rupees; None when the chain is not good enough"""
    spot = d.get('spot') or (d.get('fut') or {}).get('l')
    rows = sorted(d.get('rows') or [], key=lambda r: r['k'])
    if not spot or not rows:
        return None
    fwd = (d.get('fut') or {}).get('l') or spot
    if abs(fwd / spot - 1) > MAX_BASIS:
        fwd = spot
    now = dt.datetime.strptime(d['t'][:16].replace('T', ' '), '%Y-%m-%d %H:%M')
    end = dt.datetime.strptime(d['exp'], '%Y-%m-%d') + dt.timedelta(hours=15, minutes=30)
    t = max(MIN_T, (end - now).total_seconds() / YEAR)
    ivs = drop_odd([strike_iv(r, fwd, t) for r in rows])
    if sum(1 for v in ivs if v) < min(MIN_IV, len(rows)):
        return None
    out = []
    for r, iv in zip(rows, fill([r['k'] for r in rows], ivs)):
        g, v = greeks(fwd, r['k'], iv, t)
        g, v = g * spot * spot * 0.01 / CR, v / CR
        co, po = ((r.get(s) or {}).get('oi') or 0 for s in ('c', 'p'))
        out.append([r['k'], g * co, g * po, v * co, v * po])
    gross = sum(r[1] + r[2] for r in out)
    if not gross:
        return None
    net = sum(r[1] - r[2] for r in out)
    top = max(out, key=lambda r: r[1] + r[2])
    sig = lambda x: float('%.4g' % x)
    return {'s': d['s'], 'spot': spot, 'exp': d['exp'], 'gex': sig(net), 'gp': round(100 * net / gross, 1),
            'top': top[0], 'td': round(100 * (top[0] / spot - 1), 2), 'ts': round(100 * (top[1] + top[2]) / gross, 1),
            'vex': sig(sum(r[3] - r[4] for r in out)), 'vt': sig(sum(r[3] + r[4] for r in out)),
            'k': [[r[0]] + [sig(x) for x in r[1:]] for r in out]}


def main():
    oi = read(os.path.join(DATA, 'oi.json'))
    if not oi:
        print('GEX: no option chain snapshot yet'); return
    rows, skipped = [], []
    for o in oi['rows']:
        d = read(os.path.join(CHAIN_DIR, safe(o['s']) + '.json'))
        r = script(d) if d else None
        if r:
            r['chg'] = o.get('chg')
            rows.append(r)
        else:
            skipped.append(o['s'])
    with open(os.path.join(DATA, 'gex.json'), 'w') as f:
        json.dump({'t': oi['t'], 'rows': rows}, f, separators=(',', ':'))
    print('GEX: %d scripts, %d positive, %d negative%s' % (
        len(rows), sum(r['gex'] > 0 for r in rows), sum(r['gex'] < 0 for r in rows),
        ', skipped (no OI or IV): ' + ', '.join(skipped) if skipped else ''))
    for r in [r for r in rows if r['s'] in ('NIFTY', 'BANKNIFTY', 'RELIANCE')]:
        print('GEX sample %s: spot %g, net %g Cr per 1%% (%g%% of total), biggest gamma strike %g, net VEX %g Cr per IV point' % (
            r['s'], r['spot'], r['gex'], r['gp'], r['top'], r['vex']))


if __name__ == '__main__':
    main()
