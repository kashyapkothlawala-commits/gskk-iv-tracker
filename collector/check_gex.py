"""Check of the IV that build_gex.py works out from option prices, against Angel's own IV (prints only, saves nothing)."""
import copy
import os
import statistics as S

import build_gex as g
from oi_snapshot import CHAIN_DIR, DATA, read, safe


def q(a, p):
    a = sorted(a)
    return a[min(len(a) - 1, int(p * len(a)))] if a else float('nan')


def line(name, rel, pts):
    if rel:
        print('CHK %-34s n=%5d  diff points: median %.2f p90 %.2f | diff %%: median %.1f p90 %.1f, within 5%% %.0f%%, within 10%% %.0f%%' % (
            name, len(rel), S.median(pts), q(pts, .9), S.median(rel), q(rel, .9),
            100 * sum(x <= 5 for x in rel) / len(rel), 100 * sum(x <= 10 for x in rel) / len(rel)))


def strip(d, fn):
    d = copy.deepcopy(d)
    for r in d['rows']:
        for s in 'cp':
            if r.get(s):
                fn(r, s, r[s])
    return d


def main():
    oi = read(os.path.join(DATA, 'oi.json'))
    print('CHK snapshot', oi['t'])
    mix, side = [], {}
    buck, signed, cmp_, src, stale_cmp, few = {}, [], [], [], [], 0
    nodrop = ndrop = 0
    for o in oi['rows']:
        d = read(os.path.join(CHAIN_DIR, safe(o['s']) + '.json'))
        full = g.script(d) if d else None
        if not full or d['t'] != oi['t']:
            continue
        spot = d['spot'] or d['fut']['l']
        fwd = (d.get('fut') or {}).get('l') or spot
        if abs(fwd / spot - 1) > g.MAX_BASIS:
            fwd = spot
        now = g.dt.datetime.strptime(d['t'][:16], '%Y-%m-%d %H:%M')
        t = max(g.MIN_T, (g.dt.datetime.strptime(d['exp'], '%Y-%m-%d') + g.dt.timedelta(hours=15, minutes=30) - now).total_seconds() / g.YEAR)
        h = [x for x in d.get('hist') or [] if x[0][:10] == d['t'][:10] and x[0] < d['t']]
        prev = h[-1][4] if h else {}
        raw, kinds = [], []
        for r in sorted(d['rows'], key=lambda r: r['k']):
            s = 'c' if r['k'] >= fwd else 'p'
            x = r.get(s) or {}
            ang = x.get('iv') if x.get('iv') and 1 < x['iv'] < 300 else None
            our = g.price_iv(s, x['l'], fwd, r['k'], t) if x.get('l') and x.get('v') else None
            old = prev.get('%g' % r['k'])
            idle = bool(old and len(old) > 5 and old[4 if s == 'c' else 5] == int(round(x.get('v') or 0)))
            if ang and our:
                rel, pts = 100 * abs(our / ang - 1), abs(our - ang)
                signed.append(100 * (our / ang - 1))
                side.setdefault(s, []).append(signed[-1])
                far = abs(r['k'] / fwd - 1) * 100
                for b in ('all', 'near (within 3% of price)' if far <= 3 else 'middle (3-8%)' if far <= 8 else 'far (over 8%)',
                          'not traded since last slot' if idle else 'traded since last slot'):
                    buck.setdefault(b, ([], []))
                    buck[b][0].append(rel); buck[b][1].append(pts)
            other = (r.get('p' if s == 'c' else 'c') or {}).get('iv')
            raw.append(g.strike_iv(r, fwd, t))
            kinds.append(['angel' if ang else 'calc' if our else 'angel' if other and 1 < other < 300 else 'fill', idle])
        kept = g.drop_odd(raw)
        ndrop += sum(1 for a, b in zip(raw, kept) if a and not b); nodrop += sum(1 for a in raw if a)
        w = {'angel': 0, 'calc': 0, 'fill': 0, 'stale': 0}
        for (kind, idle), v, k in zip(kinds, kept, full['k']):
            x = k[1] + k[2]
            kind = kind if v else 'fill'
            w[kind] += x
            if kind == 'calc' and idle:
                w['stale'] += x
        tot = w['angel'] + w['calc'] + w['fill']
        na = sum(1 for (a, _), v in zip(kinds, kept) if a == 'angel' and v)
        src.append((o['s'], {a: 100 * b / tot for a, b in w.items()}, na, len(kinds)))
        # GEX with Angel IVs only against GEX with prices only, where Angel covers enough strikes to judge
        if na >= 5:
            a = g.script(strip(d, lambda r, s, x: x.update(v=0)))
            b = g.script(strip(d, lambda r, s, x: x.update(iv=None)))
            if a and b:
                cmp_.append((o['s'], a, b))
        b = g.script(strip(d, lambda r, s, x: x.update(iv=None)))
        if b:
            mix.append((o['s'], full, b))
        # leave out the strikes that did not trade since the last slot
        def noidle(r, s, x):
            old = prev.get('%g' % r['k'])
            if old and len(old) > 5 and old[4 if s == 'c' else 5] == int(round(x.get('v') or 0)):
                x['v'] = 0
        b = g.script(strip(d, noidle))
        if b:
            stale_cmp.append((o['s'], full, b))
        else:
            few += 1
    for b in ('all', 'near (within 3% of price)', 'middle (3-8%)', 'far (over 8%)', 'traded since last slot', 'not traded since last slot'):
        if b in buck:
            line(b, *buck[b])
    print('CHK signed diff %% (ours vs Angel): median %.2f, p10 %.1f, p90 %.1f' % (S.median(signed), q(signed, .1), q(signed, .9)))
    print('CHK signed by side: call %.1f, put %.1f (median %%)' % (S.median(side['c']), S.median(side['p'])))
    for name, c in (('price only vs Angel only', cmp_), ('price only vs now (all scripts)', mix), ('without idle strikes vs now', stale_cmp)):
        if not c:
            print('CHK', name, 'no scripts'); continue
        gp = [abs(a['gp'] - b['gp']) for _, a, b in c]
        vt = [100 * abs(b['vt'] / a['vt'] - 1) for _, a, b in c]
        flip = ['%s %g->%g' % (s, a['gp'], b['gp']) for s, a, b in c if (a['gex'] > 0) != (b['gex'] > 0)]
        top = ['%s %g->%g' % (s, a['top'], b['top']) for s, a, b in c if a['top'] != b['top']]
        print('CHK GEX %s: %d scripts, balance diff median %.2f p90 %.2f max %.2f, total VEX diff %% median %.1f p90 %.1f max %.1f' % (
            name, len(c), S.median(gp), q(gp, .9), max(gp), S.median(vt), q(vt, .9), max(vt)))
        print('CHK   sign changed %d: %s' % (len(flip), '; '.join(flip)))
        print('CHK   big gamma strike changed %d: %s' % (len(top), '; '.join(top[:25])))
    print('CHK scripts with too few strikes once idle ones are left out:', few)
    n = len(src)
    print('CHK scripts %d: no Angel IV at all %d, under 5 strikes %d, 5-14 %d, 15+ %d' % (
        n, sum(x[2] == 0 for x in src), sum(0 < x[2] < 5 for x in src), sum(5 <= x[2] < 15 for x in src), sum(x[2] >= 15 for x in src)))
    print('CHK half or more of the gamma from calculated IV: %d scripts; any at all: %d' % (sum(x[1]['calc'] >= 50 for x in src), sum(x[1]['calc'] > 1 for x in src)))
    for k in ('angel', 'calc', 'fill', 'stale'):
        print('CHK share of gamma %-6s median %.0f%% p90 %.0f%%' % (k, S.median(x[1][k] for x in src), q([x[1][k] for x in src], .9)))
    for k in ('fill', 'stale'):
        print('CHK most %s: %s' % (k, ', '.join('%s %.0f%%' % (x[0], x[1][k]) for x in sorted(src, key=lambda x: -x[1][k])[:25])))
        print('CHK %s over 30%%: %d scripts, over 50%%: %d' % (k, sum(x[1][k] > 30 for x in src), sum(x[1][k] > 50 for x in src)))
    print('CHK odd IVs left out: %d of %d' % (ndrop, nodrop))


if __name__ == '__main__':
    main()
