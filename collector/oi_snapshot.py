"""Option chain OI + futures OI buildup snapshot (called from fetch_iv.py at every slot).

Writes
  docs/data/chain/<SCRIPT>.json  strikes around ATM (current month): OI, change in OI, volume, LTP, IV, delta
  docs/data/oi.json              one row per script: futures price/OI change, buildup, PCR, max pain,
                                 support/resistance (highest PE/CE OI) and unusual option volume
Change in OI is measured against the last snapshot of the previous trading day.
Each chain file also keeps 'hist': every slot snapshot of the last HIST_DAYS trading days,
[ts, spot, fut ltp, fut OI, {strike: [CE OI, PE OI, CE LTP, PE LTP]}], for the OI Change window and OI-vs-time charts.
"""
import json
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
CHAIN_DIR = os.path.join(DATA, 'chain')
WIDTH = int(os.environ.get('OI_STRIKES', '15'))     # strikes on each side of ATM
HIST_DAYS = int(os.environ.get('OI_HIST_DAYS', '5'))  # trading days of slot snapshots kept for the OI-vs-time charts
GAP = float(os.environ.get('OI_GAP_SEC', '0.4'))    # pause between quote calls (rate limit)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def safe(sym):
    import re
    return re.sub(r'[^A-Z0-9_-]', '_', sym)


def read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def baseline(old, today):
    """OI to compare against: the last snapshot of an earlier day (kept for the whole day)."""
    if not old:
        return {}, None, None
    if old.get('t', '')[:10] < today:
        base = {}
        for r in old.get('rows', []):
            for side in ('c', 'p'):
                if r.get(side) and r[side].get('oi') is not None:
                    base['%s:%s' % (side, r['k'])] = r[side]['oi']
        return base, (old.get('fut') or {}).get('oi'), old.get('t')
    return old.get('base') or {}, old.get('fb'), old.get('bt')


def buildup(chg, oic):
    if chg is None or oic is None or (abs(chg) < 0.05 and abs(oic) < 0.5):
        return None
    if oic >= 0:
        return 'LB' if chg >= 0 else 'SB'    # long buildup / short buildup
    return 'SC' if chg >= 0 else 'LU'        # short covering / long unwinding


def max_pain(rows):
    best, pain = None, None
    for cand in rows:
        K = cand['k']
        p = sum((r['c'] or {}).get('oi', 0) * max(0, K - r['k']) + (r['p'] or {}).get('oi', 0) * max(0, r['k'] - K) for r in rows)
        if pain is None or p < pain:
            best, pain = K, p
    return best


def _i(v):
    return None if v is None else int(round(v))


def history(hist, ts, spot, fut, rows):
    """add this slot to the per-slot history and keep the last HIST_DAYS trading days"""
    snap = {('%g' % r['k']): [_i((r['c'] or {}).get('oi')), _i((r['p'] or {}).get('oi')), (r['c'] or {}).get('l'), (r['p'] or {}).get('l')]
            for r in rows}
    hist = [h for h in hist if h and h[0] != ts] + [[ts, spot, fut and fut.get('l'), fut and fut.get('oi'), snap]]
    hist.sort(key=lambda h: h[0])
    days = sorted({h[0][:10] for h in hist})[-HIST_DAYS:]
    return [h for h in hist if h[0][:10] in days]


def collect(api, ts, atm, opt_tok, fut_tok, chains, quotes, spot_tok, dry=False):
    today = ts[:10]
    strikes = defaultdict(list)
    for (n, e, k, _t) in opt_tok:
        if n in atm and e == atm[n][0]:
            strikes[n].append(k)
    pick, want = {}, []
    for n, (e, k_atm) in atm.items():
        ks = sorted(set(strikes[n]))
        if not ks:
            continue
        i = min(range(len(ks)), key=lambda j: abs(ks[j] - k_atm))
        sel = ks[max(0, i - WIDTH): i + WIDTH + 1]
        toks = {}
        for k in sel:
            for t in ('CE', 'PE'):
                tok = opt_tok.get((n, e, k, t))
                if tok:
                    toks[(k, t)] = tok
                    want.append(tok)
        ft = fut_tok.get((n, e))
        if ft:
            want.append(ft)
        pick[n] = (e, sel, toks, ft)
    q = api.full({'NFO': want}, gap=GAP)
    print('OI: quotes %d of %d' % (len(q), len(want)))
    if not q:
        return

    os.makedirs(CHAIN_DIR, exist_ok=True)
    summary = []
    screen = []   # every strike of every script, for the options screener page
    for n, (e, sel, toks, ft) in pick.items():
        greek = {}
        for g in chains.get(n) or []:
            k, t = num(g.get('strikePrice')), str(g.get('optionType', ''))[:2].upper()
            if k is not None:
                iv = num(g.get('impliedVolatility'))
                if iv is not None and 0 < iv < 3:
                    iv *= 100
                greek[(round(k, 2), t)] = (iv, num(g.get('delta')))
        path = os.path.join(CHAIN_DIR, safe(n) + '.json')
        old = read(path)
        base, fbase, bt = baseline(old, today)
        rows = []
        for k in sel:
            row = {'k': k, 'c': None, 'p': None}
            for t, side in (('CE', 'c'), ('PE', 'p')):
                r = q.get(str(toks.get((k, t))))
                if not r:
                    continue
                oi = num(r.get('opnInterest')) or 0
                b = base.get('%s:%s' % (side, k))
                iv, de = greek.get((round(k, 2), t), (None, None))
                row[side] = {'l': num(r.get('ltp')), 'ch': num(r.get('netChange')), 'oi': oi,
                             'd': None if b is None else oi - b, 'v': num(r.get('tradeVolume')) or 0,
                             'iv': round(iv, 2) if iv else None, 'de': round(de, 3) if de is not None else None}
            if row['c'] or row['p']:
                rows.append(row)
        if not rows:
            continue
        fr = q.get(str(ft)) if ft else None
        fut = None
        if fr:
            fut = {'l': num(fr.get('ltp')), 'chg': num(fr.get('percentChange')), 'oi': num(fr.get('opnInterest')),
                   'v': num(fr.get('tradeVolume'))}
        spot = quotes.get(spot_tok.get(n) or '')
        ce_oi = sum((r['c'] or {}).get('oi', 0) for r in rows)
        pe_oi = sum((r['p'] or {}).get('oi', 0) for r in rows)
        out = {'s': n, 't': ts, 'exp': e.isoformat(), 'spot': spot, 'atm': atm[n][1], 'fut': fut,
               'base': base, 'fb': fbase, 'bt': bt, 'rows': rows,
               'hist': history((old or {}).get('hist') or [], ts, spot, fut, rows)}
        if not dry:
            with open(path, 'w') as f:
                json.dump(out, f, separators=(',', ':'))
        oic = None
        if fut and fut.get('oi') and fbase:
            oic = round(100.0 * (fut['oi'] - fbase) / fbase, 2)
        chg = fut.get('chg') if fut else None
        # unusual activity: option strikes trading much more than their open interest
        ua = []
        for r in rows:
            for side, t in (('c', 'CE'), ('p', 'PE')):
                x = r[side]
                if x and x['v'] and x['oi'] and x['v'] >= 2 * x['oi']:
                    ua.append([t, r['k'], round(x['v'] / x['oi'], 1), x['v']])
        top_vol = sorted((u[3] for u in ua), reverse=True)[:5]
        ua = sorted([u for u in ua if u[3] in top_vol], key=lambda u: -u[2])[:3]
        sup = max(rows, key=lambda r: (r['p'] or {}).get('oi', 0))['k']
        res = max(rows, key=lambda r: (r['c'] or {}).get('oi', 0))['k']
        for r in rows:
            for side, t in (('c', 'CE'), ('p', 'PE')):
                x = r[side]
                if x and x.get('l'):
                    screen.append([n, t, r['k'], x['l'], _i(x['oi']), _i(x['d']), _i(x['v']), x['iv'], x['de'],
                                   round(100.0 * (r['k'] / spot - 1), 2) if spot else None])
        summary.append({
            's': n, 'px': fut and fut.get('l'), 'spot': spot, 'chg': chg, 'oi': fut and fut.get('oi'), 'oic': oic,
            'bu': buildup(chg, oic), 'vol': fut and fut.get('v'),
            'pcr': round(pe_oi / ce_oi, 2) if ce_oi else None, 'mp': max_pain(rows), 'sup': sup, 'res': res,
            'cd': sum((r['c'] or {}).get('d') or 0 for r in rows), 'pd': sum((r['p'] or {}).get('d') or 0 for r in rows),
            'ov': sum((r['c'] or {}).get('v', 0) + (r['p'] or {}).get('v', 0) for r in rows),
            'ua': [u[:3] for u in ua], 'exp': e.isoformat()})
    print('OI: chains %d' % len(summary))
    if dry:
        for r in summary[:5]:
            print('DRY OI', r)
        return
    with open(os.path.join(DATA, 'oi.json'), 'w') as f:
        json.dump({'t': ts, 'rows': summary}, f, separators=(',', ':'))
    # [script, CE/PE, strike, LTP, OI, OI change, volume, IV, delta, strike vs price %]
    with open(os.path.join(DATA, 'opt_screen.json'), 'w') as f:
        json.dump({'t': ts, 'rows': screen}, f, separators=(',', ':'))
