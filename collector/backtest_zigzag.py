"""Backtest of the Zigzag scanner (zigzag.html) on the full price / IV history.

Question: if on a day we pick the scripts the scanner ranks highest, do they really
 1) keep zigzagging over the next days, and
 2) make money as a delta-hedged long ATM straddle (long gamma), and the "short gamma"
    picks as a delta-hedged short straddle?

Method (no look-ahead: every signal uses data up to that day's close only)
 - Same path and hedge rule as the page: each day O -> Low/High -> Close (daily candles),
   delta made neutral whenever price moves STEP % from the last hedge.
 - Scores exactly as the page: activity = 0.6*zigzag/N + 0.4*zigzag-per-day(20D),
   long = activity * RV/IV, short = (IV/RV) / (1 + activity).
 - Every HOLD trading days (non-overlapping): buy an ATM straddle at the close with
   21 trading days to expiry, priced with Black-Scholes at that day's ATM IV, hedge with
   futures on the same grid for HOLD days, close at the IV of the exit day.
   Before real IV exists the 20-day historical volatility is used as the IV (shown apart).
 - IVP filters (real IV only): long picks only among IVP < 30, short picks only among IVP > 70.
 - P&L in % of the premium paid. "Net" takes off rough costs: 1 % of premium on entry+exit
   and 0.03 % of the futures value traded at each hedge.

Writes docs/data/zigzag_bt.json (shown on the Zigzag page) and prints a summary
(also to the GitHub job summary). Past results, not a guarantee.
"""
import datetime as dt
import glob
import json
import math
import os
import statistics as stt
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HOLD = int(os.environ.get('BT_HOLD', 5))
TOP = int(os.environ.get('BT_TOP', 10))
TDAYS = 21                      # straddle life at entry, trading days
COST_OPT, COST_FUT = 0.01, 0.0003
LOOKS = (1, 2, 5)
STEPS = (1.0, 1.5, 2.0)
SKIP = {'INDIAVIX'}
LN4 = 4 * math.log(2)


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def straddle(S, K, sig, T):
    """value and delta of an ATM call+put, r = 0"""
    if T <= 1e-9:
        return abs(S - K), (1.0 if S > K else -1.0 if S < K else 0.0)
    v = sig * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * v * v) / v
    d2 = d1 - v
    c = S * ncdf(d1) - K * ncdf(d2)
    p = c - S + K
    return c + p, 2 * ncdf(d1) - 1


def load():
    px, iv = {}, {}
    for p in glob.glob(os.path.join(DATA, 'px', '*.json')):
        d = json.load(open(p))
        rows = [r for r in d.get('d', []) if r[4] and r[2] >= r[3] > 0]
        if d['symbol'] not in SKIP and len(rows) > 60:
            px[d['symbol']] = rows
    for p in glob.glob(os.path.join(DATA, 'sym', '*.json')):
        d = json.load(open(p))
        daily = {}
        for ts, v in d.get('iv', []):
            if v and 3 < v < 250:
                daily[ts[:10]] = v
        iv[d['symbol']] = daily
    return px, iv


def ivp_series(daily):
    """date -> IV percentile vs the previous year of readings (needs 120+ readings)"""
    ds = sorted(daily)
    out = {}
    for i, d in enumerate(ds):
        lo = (dt.date.fromisoformat(d) - dt.timedelta(days=365)).isoformat()
        prev = [daily[x] for x in ds[max(0, i - 260):i] if x >= lo]
        if len(prev) >= 120:
            out[d] = 100 * sum(v < daily[d] for v in prev) / len(prev)
    return out


def day_path(r):
    o, h, l, c = r[1:5]
    return [o, l, h, c] if c >= o else [o, h, l, c]


def features(rows, step):
    """per day: zigzag count of a continuous grid hedge, Parkinson term, HV20"""
    lg = math.log(1 + step / 100)
    k, dirn = round(math.log(rows[0][4]) / lg), 0     # fixed ladder of hedge prices, as on the page
    zz, pk, hv = [0], [0.0], [None]
    rets = []
    for i in range(1, len(rows)):
        z = 0
        for x in [rows[i - 1][4]] + day_path(rows[i]):
            while True:
                if x >= math.exp((k + 1) * lg):
                    k += 1; m = 1
                elif x <= math.exp((k - 1) * lg):
                    k -= 1; m = -1
                else:
                    break
                if dirn and m != dirn:
                    z += 1
                dirn = m
        zz.append(z)
        pk.append(math.log(rows[i][2] / rows[i][3]) ** 2)
        rets.append(math.log(rows[i][4] / rows[i - 1][4]))
        hv.append(stt.pstdev(rets[-20:]) * math.sqrt(252) * 100 if len(rets) >= 20 else None)
    return zz, pk, hv


def simulate(rows, t, sig_in, sig_out, step):
    """delta-hedged long ATM straddle from close of day t for HOLD days.
    returns (gross % of premium, net %, zigzags in the holding period, hedges)"""
    S0 = rows[t][4]
    K, g = S0, step / 100
    T0 = TDAYS / 252
    V0, d0 = straddle(S0, K, sig_in, T0)
    if V0 <= 0:
        return None
    h, last, anchor, dirn = -d0, S0, S0, 0
    fut, cost, zz, hd = 0.0, COST_OPT * V0, 0, 0
    for k in range(1, HOLD + 1):
        pts = day_path(rows[t + k])
        for j, x in enumerate(pts):
            tau = T0 - (k - 1 + (j + 1) / len(pts)) / 252
            # walk from the last price to x; the hedge trades AT each grid level it crosses
            # (like a stop/limit order), never at the day's extreme
            while True:
                if x >= anchor * (1 + g):
                    anchor *= 1 + g; m = 1
                elif x <= anchor * (1 - g):
                    anchor *= 1 - g; m = -1
                else:
                    break
                fut += h * (anchor - last); last = anchor
                if dirn and m != dirn:
                    zz += 1
                dirn = m; hd += 1
                _, dl = straddle(anchor, K, sig_in, max(tau, 1e-6))
                cost += COST_FUT * abs(-dl - h) * anchor
                h = -dl
            fut += h * (x - last); last = x
    V1, _ = straddle(last, K, sig_out, T0 - HOLD / 252)
    cost += COST_OPT * V1
    gross = (V1 - V0 + fut) / V0 * 100
    return gross, gross - cost / V0 * 100, zz, hd


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def agg(lst):
    """lst of (gross, net, fzz) -> summary"""
    if not lst:
        return {'n': 0}
    g = [x[0] for x in lst]
    return {'n': len(lst), 'mean': round(stt.mean(g), 2), 'med': round(stt.median(g), 2),
            'win': round(100 * sum(x > 0 for x in g) / len(g), 1),
            'net': round(stt.mean(x[1] for x in lst), 2),
            'zz': round(stt.mean(x[2] for x in lst) / HOLD, 2),
            'p10': round(pct(g, 0.1), 1), 'p90': round(pct(g, 0.9), 1)}


def main():
    px, iv = load()
    ivps = {s: ivp_series(v) for s, v in iv.items()}
    print('backtest: scripts', len(px), '· with IV', sum(1 for s in px if iv.get(s)))
    # common calendar
    cal = sorted({r[0] for rows in px.values() for r in rows})
    entry_days = set(cal[25::HOLD])
    eras = [('hv', '2011-01-01', '2021-12-31'), ('iv', '2022-01-01', '9999')]
    out_cfg, deciles, per_sym = [], {}, defaultdict(lambda: {'L': [], 'S': [], 'pL': [], 'pS': []})
    for step in STEPS:
        feats = {s: features(rows, step) for s, rows in px.items()}
        # one straddle simulation per (script, entry day); reused by every lookback
        sims = {}
        for s, rows in px.items():
            zz, pk, hv = feats[s]
            for t in range(25, len(rows) - HOLD):
                d = rows[t][0]
                if d not in entry_days:
                    continue
                ivs = iv.get(s, {})
                real = d >= '2022-01-01'
                sig = ivs.get(d) if real else hv[t]
                if not sig:
                    continue
                sig_out = (ivs.get(rows[t + HOLD][0]) or sig) if real else sig
                r = simulate(rows, t, sig / 100, sig_out / 100, step)
                if r:
                    sims[(s, d)] = (t, sig, r, ivps.get(s, {}).get(d) if real else None)
        for N in LOOKS:
            by_day = defaultdict(list)
            for (s, d), (t, sig, r, ivp) in sims.items():
                zz, pk, hv = feats[s]
                act = 0.6 * sum(zz[t - N + 1:t + 1]) / N + 0.4 * sum(zz[t - 19:t + 1]) / 20
                rv = math.sqrt(sum(pk[t - N + 1:t + 1]) / N / LN4 * 252) * 100
                q = rv / sig
                by_day[d].append({'s': s, 'L': act * q * 10, 'S': (1 / max(q, 0.05)) / (1 + act) * 10,
                                  'g': r[0], 'n': r[1], 'z': r[2], 'p': ivp})
            for era, a, b in eras:
                groups = {'long': [], 'all': [], 'short': [], 'long_lo': [], 'all_lo': [], 'all_hi': [], 'short_hi': []}
                dec, decp = defaultdict(list), defaultdict(list)
                T3 = lambda x: (x['g'], x['n'], x['z'])
                S3 = lambda x: (-x['g'], -x['g'] - (x['g'] - x['n']), x['z'])
                for d, lst in by_day.items():
                    if not (a <= d <= b) or len(lst) < 3 * TOP:
                        continue
                    lst.sort(key=lambda x: -x['L'])
                    for k, x in enumerate(lst):
                        dec[min(9, k * 10 // len(lst))].append((x['g'], x['n'], x['z']))
                    groups['long'] += [(x['g'], x['n'], x['z']) for x in lst[:TOP]]
                    groups['all'] += [(x['g'], x['n'], x['z']) for x in lst]
                    sh = sorted(lst, key=lambda x: -x['S'])[:TOP]
                    # short straddle P&L is the opposite of the long one (costs paid both ways)
                    groups['short'] += [(-x['g'], -x['g'] - (x['g'] - x['n']), x['z']) for x in sh]
                    # IV percentile filters (real IV only): long only when IVP < 30, short only when IVP > 70
                    if era == 'iv':
                        lo = [x for x in lst if x['p'] is not None and x['p'] < 30]
                        hi = [x for x in lst if x['p'] is not None and x['p'] > 70]
                        groups['long_lo'] += [T3(x) for x in lo[:TOP]]
                        groups['all_lo'] += [T3(x) for x in lo]
                        groups['all_hi'] += [S3(x) for x in hi]
                        groups['short_hi'] += [S3(x) for x in sorted(hi, key=lambda x: -x['S'])[:TOP]]
                        for x in lst:
                            if x['p'] is not None:
                                decp[min(9, int(x['p'] // 10))].append(T3(x))
                    if step == 1.5 and N == 5 and era == 'iv':
                        for x in lst:
                            per_sym[x['s']]['L'].append(x['g'])
                        for x in lst[:TOP]:
                            per_sym[x['s']]['pL'].append(x['g'])
                        for x in sh:
                            per_sym[x['s']]['pS'].append(-x['g'])
                for gname, lst in groups.items():
                    out_cfg.append({'era': era, 'N': N, 'step': step, 'grp': gname, **agg(lst)})
                deciles[f'{era}_{N}_{step}'] = [agg(dec[k]) for k in range(10)]
                if era == 'iv':
                    deciles[f'ivp_{N}_{step}'] = [agg(decp[k]) for k in range(10)]
        print('step', step, 'done, simulations', len(sims))
    syms = []
    for s, v in per_sym.items():
        if len(v['L']) >= 20:
            syms.append({'s': s, 'n': len(v['L']), 'lm': round(stt.mean(v['L']), 2),
                         'lw': round(100 * sum(x > 0 for x in v['L']) / len(v['L']), 1),
                         'pl': len(v['pL']), 'plm': round(stt.mean(v['pL']), 2) if v['pL'] else None,
                         'ps': len(v['pS']), 'psm': round(stt.mean(v['pS']), 2) if v['pS'] else None})
    res = {'built': dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M'), 'hold': HOLD, 'top': TOP, 'tdays': TDAYS,
           'from': cal[0] if cal else None, 'to': cal[-1] if cal else None,
           'cfg': out_cfg, 'dec': deciles, 'sym': sorted(syms, key=lambda x: -x['lm'])}
    with open(os.path.join(DATA, 'zigzag_bt.json'), 'w') as f:
        json.dump(res, f, separators=(',', ':'))
    # summary (aggregates only: the repository and its logs are public)
    lines = ['## Zigzag backtest (%s to %s, hold %d days, top %d)' % (res['from'], res['to'], HOLD, TOP), '',
             '| era | look | step | group | trades | mean % prem | median | win % | net % | zigzag/day |',
             '|---|---|---|---|---|---|---|---|---|---|']
    for r in out_cfg:
        if r['n']:
            lines.append('| %s | %dD | %.1f | %s | %d | %.2f | %.2f | %.1f | %.2f | %.2f |' % (
                r['era'], r['N'], r['step'], r['grp'], r['n'], r['mean'], r['med'], r['win'], r['net'], r['zz']))
    if 'ivp_5_1.5' in deciles:
        lines += ['', 'Long straddle by IVP decile (0 = IVP 0-10): mean % / win % / trades',
                  ' · '.join('%d: %s/%s/%s' % (i, d.get('mean'), d.get('win'), d.get('n')) for i, d in enumerate(deciles['ivp_5_1.5']))]
    for k in ('iv_5_1.5', 'hv_5_1.5'):
        if k in deciles:
            lines += ['', 'Long-score deciles %s (0 = highest score): mean %% / win %% / zigzag per day' % k,
                      ' · '.join('%d: %s/%s/%s' % (i, d.get('mean'), d.get('win'), d.get('zz')) for i, d in enumerate(deciles[k]))]
    txt = '\n'.join(lines)
    print(txt)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(txt + '\n')


if __name__ == '__main__':
    main()
