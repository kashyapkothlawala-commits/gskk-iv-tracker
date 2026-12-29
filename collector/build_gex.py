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
MIN_IV = 5               # strikes with an IV needed before a script is shown


def greeks(fwd, k, iv, t):
    """Black-76 gamma (per rupee) and vega (per 1 IV point) of one share; the same for call and put."""
    sd = iv / 100.0 * math.sqrt(t)
    d1 = math.log(fwd / k) / sd + sd / 2
    pdf = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    return pdf / (fwd * sd), fwd * pdf * math.sqrt(t) / 100.0


def strike_iv(row, fwd):
    """IV of a strike: the out-of-the-money side first (it trades more), else the other side."""
    for side in (('c', 'p') if row['k'] >= fwd else ('p', 'c')):
        iv = (row.get(side) or {}).get('iv')
        if iv and 1 < iv < 300:
            return iv
    return None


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
    ivs = [strike_iv(r, fwd) for r in rows]
    if sum(1 for v in ivs if v) < min(MIN_IV, len(rows)):
        return None
    now = dt.datetime.strptime(d['t'][:16].replace('T', ' '), '%Y-%m-%d %H:%M')
    end = dt.datetime.strptime(d['exp'], '%Y-%m-%d') + dt.timedelta(hours=15, minutes=30)
    t = max(MIN_T, (end - now).total_seconds() / YEAR)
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
