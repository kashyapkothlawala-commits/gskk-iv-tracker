"""Data of the Support / Resistance staging page (docs/mtf.html), made after the market closes.

  python mtf/build.py <candle folder> [--dry <out folder>]

Private bucket 'owner' (no page right is set for these files, so only the admin can read them):
  mtf.json.gz          all scripts: levels of the last complete candle of every timeframe, zones, trend, CPR
  mtf/<SCRIPT>.json.gz candles for the chart: 5 minutes of the last 12 days, and days of the last 2 years
  mtf_backtest.json    written by mtf/backtest.py
Levels stay as they are until the next evening; the page says from which candle each one comes.
"""
import datetime as dt
import gzip
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data  # noqa: E402
import engine as E  # noqa: E402

CHART, LOOK = 12, 5          # days of 5-minute candles for the chart; days in which a zone's touches are counted
SHOW = 40                    # zones below this score are not sent


def next_day(day):
    import nse_holidays
    off, d = nse_holidays.fill(set(), day.year, day.year + 1), day + dt.timedelta(days=1)
    while d.weekday() > 4 or d in off:
        d += dt.timedelta(days=1)
    return d


def status(lo, hi, h, l, c, a, last):
    """(state, touches) of a zone in the last days: F fresh, T tested, B broken (price crossed it and did not come back to it),
    R retested (crossed, then touched again from the other side)"""
    side = 1 if hi < last else -1                     # 1 = support now
    inn = (l <= hi) & (h >= lo)
    n = int((inn & ~np.r_[False, inn[:-1]]).sum())
    beyond = c < lo - .1 * a if side > 0 else c > hi + .1 * a
    if not n and not beyond.any():
        return 'F', 0
    if beyond.any():
        i = int(np.flatnonzero(beyond)[-1])                            # last close on the other side
        back = np.flatnonzero(c[i:] > hi if side > 0 else c[i:] < lo)  # when it was through the zone
        return ('R' if len(back) and inn[i + back[0] + 1:].any() else 'B'), n
    return 'T', n


def virgin(c, lv, k_max=12):
    """CPRs whose own period passed without a touch and that nobody touched since: [(age, BC, TC)]"""
    tc, bc = lv.M[:, E.NAMES.index('CPR TC')], lv.M[:, E.NAMES.index('CPR BC')]
    out, n = [], len(c.c)
    for k in range(max(0, n - 1 - k_max), n - 1):
        if (c.l[k + 1:] > tc[k]).all() or (c.h[k + 1:] < bc[k]).all():
            out.append([n - 1 - k, r2(bc[k]), r2(tc[k])])
    return out


def r2(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 2)


def one(args):
    s, rows, folder, nxt, asof = args
    b5, bd = data.script(s, rows, folder, dt.date.fromisoformat(asof) - dt.timedelta(days=200))
    vw, tfs, sets, cl = E.anchors(b5, bd), {}, {}, {}
    fresh = b5 is not None and len(b5.days) > 25 and int(b5.days[-1]) == int(asof.replace('-', ''))
    for tf in E.TF:
        if tf in E.MINUTES:
            if not fresh:
                continue
            c = E.candles(b5, tf)
            lv = E.levels(c, b5, vw[tf], E.starts(b5), [len(c.c) - 1])
            at = '%s %02d:%02d' % (asof, *divmod(555 + int(c.k[-1]) * E.MINUTES[tf], 60))
        else:
            c = E.higher(bd, tf, nxt)
            lv = E.levels(c, bd, vw[tf], None, [len(c.c) - 1])
            at = bd.days[c.end[-1] - 1]
        if len(c.c) < 20:
            continue
        w = lv.width[-100:]
        tfs[tf] = {'t': int(lv.trend[-1]), 'w': round(float(w[-1]), 2), 'nw': int((w < w[-1]).mean() < .2), 'at': at, 'a': r2(lv.atr[-1]),
                   'v': [r2(x) for x in lv.M[-1]]}
        if tf in ('D', 'W', 'M'):
            vc = virgin(c, lv)
            if vc:
                tfs[tf]['vc'] = vc
        sets[tf], cl[tf] = lv.M[-1], lv
    if 'D' not in tfs:
        return s, None, None
    a, last = float(cl['D'].atr[-1]), float(bd.c[-1])
    p, t, f, _ = E.stack(sets)
    q = np.abs(p - last) < 6 * a
    z, zs = E.zones(p[q], t[q], f[q], a), []
    if fresh:
        i = b5.di >= len(b5.days) - LOOK
        h, l, c = b5.h[i], b5.l[i], b5.c[i]
    else:
        h, l, c = bd.h[-LOOK:], bd.l[-LOOK:], bd.c[-LOOK:]
    for i in np.flatnonzero(z.score >= SHOW):
        st, n = status(z.lo[i], z.hi[i], h, l, c, a, last)
        zs.append([r2(z.lo[i]), r2(z.hi[i]), int(round(z.score[i])), int(z.logic[i]), int(round(z.tfs[i])),
                   int(z.T[i] @ (1 << np.arange(6))), int(z.F[i] @ (1 << np.arange(5))), int(z.n[i]), st, n])
    v20 = bd.v[-21:-1]
    out = {'c': r2(last), 'pc': r2(bd.c[-2]), 'a': r2(a), 'tf': tfs, 'z': zs, 'vr': round(float(bd.v[-1] / v20.mean()), 2) if v20.mean() > 0 and s not in data.INDEX else None,
           'ix': int(s in data.INDEX)}
    return s, out, chart(b5 if fresh else None, bd)


def chart(b5, bd):
    o = {'d': [bd.days[-500:], *([round(float(v), 2) for v in getattr(bd, k)[-500:]] for k in 'ohlc'), [int(v) for v in bd.v[-500:]]]}
    if b5 is not None:
        i = b5.di >= len(b5.days) - CHART
        for d in np.flatnonzero(b5.cas):                    # the day ends with the price of the closing auction, as in the candles
            e = np.searchsorted(b5.di, d, 'right') - 1
            b5.c[e], b5.h[e], b5.l[e] = b5.close[d], max(b5.h[e], b5.close[d]), min(b5.l[e], b5.close[d])
        o['m'] = [b5.days[-CHART:].tolist(), ((b5.di[i] - b5.di[i][0]) * 75 + b5.slot[i]).tolist(),
                  *([round(float(v), 2) for v in getattr(b5, k)[i]] for k in 'ohlc'), [int(v) for v in b5.v[i]]]
    return o


def pack(o):
    return gzip.compress(json.dumps(o, separators=(',', ':')).encode(), 9, mtime=0)


def main():
    folder, dry = sys.argv[1], sys.argv[3] if '--dry' in sys.argv else None
    px = data.daily(data.ex_dates())
    asof = max(r[-1][0] for r in px.values())
    nxt = next_day(dt.date.fromisoformat(asof)).isoformat()
    jobs = [(s, r, folder, nxt, asof) for s, r in sorted(px.items()) if r[-1][0] == asof]
    out, files = {}, {}
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        for s, o, c in ex.map(one, jobs, chunksize=4):
            if o:
                out[s], files[s] = o, pack(c)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    head = pack({'v': 1, 'asof': asof, 'next': nxt, 'made': now.strftime('%Y-%m-%d %H:%M'), 'names': E.NAMES, 'core': E.COUNTED.astype(int).tolist(),
                 'fam': [E.FAMS.index(E.FAMILY[n]) for n in E.NAMES], 'q': out})
    full = sum(len(o['tf']) == 6 for o in out.values())
    print('mtf: %d scripts (%d with all 6 timeframes), close of %s, %d KB + %d KB charts' % (
        len(out), full, asof, len(head) // 1024, sum(map(len, files.values())) // 1024))
    if dry:
        os.makedirs(dry + '/mtf', exist_ok=True)
        open(dry + '/mtf.json.gz', 'wb').write(head)
        for s, b in files.items():
            open('%s/mtf/%s.json.gz' % (dry, s.replace('&', '_')), 'wb').write(b)
        return
    from paper_calls import storage
    b = storage()
    opt = {'content-type': 'application/gzip', 'upsert': 'true', 'cache-control': '0'}
    import store
    for s, x in files.items():
        store.retry(b.upload, 'mtf/%s.json.gz' % s.replace('&', '_'), x, opt)
    b.upload('mtf.json.gz', head, opt)


if __name__ == '__main__':
    main()
