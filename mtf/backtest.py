"""Does the price really turn at these levels more often than at any other price nearby?

  python mtf/backtest.py run <candle folder> <out.npz>     all scripts (needs docs/data/px)
  python mtf/backtest.py show <out.npz>                    tables

A level of candle k counts only until candle k+1 is complete. Event = the price comes to the level for the first time from
at least START away. All distances are in ATR of the level's own timeframe:
  turn  = TURN back from the level; break = a close BREAK beyond it; what comes first (both in one candle = break)
Comparison, same moment and same rules:  near = the same level moved by 0.25 to 0.75 ATR up or down at random
                                         mix  = the same kind of level taken from another, random candle of the script
If a level is worth nothing, all three turn equally often. Months are the unit for the error, because all stocks move together.
"""
import datetime as dt
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data  # noqa: E402
import engine as E  # noqa: E402

START, TURN, BREAK, COST = 0.25, 0.5, 0.25, 0.065          # COST: % of the price for a round trip in stock futures
HORIZON = {'1H': 36, '75m': 45, '4H': 135, 'D': 225, 'W': 15, 'M': 63}     # base candles until the trade is closed anyway
BACK = {'1H': 36, '75m': 45, '4H': 135, 'D': 225, 'W': 15, 'M': 63}        # false break: closes inside again within 3 candles
KINDS = ('real', 'near', 'mix')
ST = ('n', 'turn', 'break', 'false', 'gain_atr', 'net_pct', 'mfe', 'mae')
Y0, MONTHS = 2011, 12 * 17
SIDE = ('with', 'against', 'flat')                         # level against the trend of its own timeframe
STEP, DRAWS = 3, 100                                       # zones: every 3rd day, draws of the chance cut
BINS = {'final': (0, 20, 40, 60, 75, 90), 'raw': (0, 40, 60, 75, 90), 'logic': (0, 30, 60, 80, 95), 'tfs': (0, 30, 60, 80, 99)}


def race(b, j, L, s, A, hz, back):
    """events (first candle j, level L, side s: 1 support, -1 resistance) -> 7 numbers each"""
    n, N = len(j), len(b.c)
    turn, brk, false, gain, mfe, mae = (np.zeros(n) for _ in range(6))
    at = np.full(n, N)
    live = np.arange(n)
    for u in range(hz + 1):
        live = live[j[live] + u < N]
        if not len(live):
            break
        i, l, d, a = j[live] + u, L[live], s[live], A[live]
        c = d * (b.c[i] - l) / a
        best, worst = d * (np.where(d > 0, b.h[i], b.l[i]) - l) / a, d * (np.where(d > 0, b.l[i], b.h[i]) - l) / a
        gain[live] = c
        mae[live] = np.minimum(mae[live], worst)
        if u:
            mfe[live] = np.maximum(mfe[live], best)
        x = c < -BREAK
        w = ~x & (best >= TURN) & (u > 0)
        brk[live[x]], at[live[x]] = 1, i[x]
        turn[live[w]], gain[live[w]] = 1, TURN
        live = live[~(x | w)]
    live = np.flatnonzero(brk)
    for u in range(1, back + 1):
        live = live[at[live] + u < N]
        if not len(live):
            break
        ok = s[live] * (b.c[at[live] + u] - L[live]) > 0
        false[live[ok]] = 1
        live = live[~ok]
    return np.stack([np.ones(n), turn, brk, false, gain, 100 * gain * A / L - COST, np.minimum(mfe, TURN), np.maximum(mae, -3)], 1)


def touches(b, a, z, P, p0, A):
    """first touch of the prices P[k, m] in the base candles a[k] ... z[k]-1 -> (k, m, candle, side)"""
    w = int((z - a).max()) if len(a) else 0
    if w <= 0:
        return (np.empty(0, int),) * 4
    idx = a[:, None] + np.arange(w)
    out = idx >= z[:, None]
    idx = np.minimum(idx, len(b.c) - 1)
    hi = np.maximum.accumulate(np.where(out, -np.inf, b.h[idx]), 1)
    lo = np.minimum.accumulate(np.where(out, np.inf, b.l[idx]), 1)
    side = np.where(P < p0[:, None], 1, -1)
    far = np.abs(P - p0[:, None]) >= START * A[:, None]                # nan = no level
    k, m = np.nonzero(far)
    L, s = P[k, m], side[k, m]
    f = np.empty(len(k), int)
    for i in range(0, len(k), 200000):
        q = slice(i, i + 200000)
        f[q] = np.where(s[q] > 0, (lo[k[q]] > L[q, None]).sum(1), (hi[k[q]] < L[q, None]).sum(1))
    ok = f < (z - a)[k]
    k, m, L, s, j = k[ok], m[ok], L[ok], s[ok], (a[k] + f)[ok]
    ok = s * (b.o[j] - L) / A[k] > -BREAK                              # opened far beyond it: nobody could trade there
    return k[ok], m[ok], j[ok], s[ok]


def month(days):
    return np.array([(int(str(d)[:4]) - Y0) * 12 + int(str(d).replace('-', '')[4:6]) - 1 for d in days])


def add(out, cells, res):
    shape = out.shape[:-1]
    c = np.ravel_multi_index(cells, shape)
    for i in range(len(ST)):
        out[..., i] += np.bincount(c, res[:, i], int(np.prod(shape))).reshape(shape)


def fakes(r, M, c, A):
    near = M + r.choice([-1, 1], M.shape) * r.uniform(.25, .75, M.shape) * A[:, None]
    off = (M - c[:, None]) / A[:, None]
    ok = np.flatnonzero(np.isfinite(A))
    mix = np.full(M.shape, np.nan)
    mix[ok] = c[ok, None] + off[r.permutation(ok)] * A[ok, None]
    return M, near, mix


def test_script(args):
    s, rows, folder = args
    r = np.random.default_rng(abs(hash_of(s)))
    b5, bd = data.script(s, rows, folder) if folder else rows
    lev = np.zeros((6, len(E.NAMES), 3, 3, MONTHS, len(ST)), 'f8')
    zon = {k: np.zeros((len(v), 2, MONTHS, len(ST)), 'f8') for k, v in BINS.items()}
    have = b5 is not None and len(b5.days) > 80
    vw, day0 = E.anchors(b5 if have else None, bd), E.starts(b5) if have else None
    sets, m5 = {}, month(b5.days)[b5.di] if have else None
    md = month(bd.days)
    dpos = {int(d.replace('-', '')): i for i, d in enumerate(bd.days)}
    for t, tf in enumerate(E.TF):
        if tf in E.MINUTES:
            if not have:
                continue
            base, c, mon = b5, E.candles(b5, tf), m5
            lv = E.levels(c, b5, vw[tf], day0)
            a = lv.end
        else:
            c = E.higher(bd, tf)
            lv = E.levels(c, bd, vw[tf])
            base, a, mon = bd, lv.end, md
        sets[tf] = lv
        M, C, A = lv.M, lv.c, lv.atr
        if tf == 'D':                                      # daily levels are tested inside the day, on 5-minute candles
            if not have:
                continue
            row = np.array([dpos[int(d)] for d in b5.days])
            i = np.arange(1, len(row))
            i = i[row[i] - 1 >= 0]
            M, C, A, tr = M[row[i] - 1], C[row[i] - 1], A[row[i] - 1], lv.trend[row[i] - 1]
            base, mon, a, z = b5, m5, day0[i], np.r_[day0, len(b5.c)][i + 1]
        else:
            z = np.r_[a[1:], min(len(base.c), a[-1] + HORIZON[tf] // 3)]
            tr = lv.trend
        for kind, P in enumerate(fakes(r, M, C, A)):
            k, m, j, sd = touches(base, a, z, P, C, A)
            if len(k):
                res = race(base, j, P[k, m], sd, A[k], HORIZON[tf], BACK[tf])
                g = np.where(tr[k] == 0, 2, np.where(tr[k] == sd, 0, 1))
                add(lev[t], (m, np.full(len(k), kind), g, mon[j]), res)
    if have:
        zone_test(r, b5, bd, sets, dpos, day0, m5, zon)
    return s, lev, zon


def zone_test(r, b5, bd, sets, dpos, day0, m5, zon):
    """the zones of the page as they stood in the evening, tested on the next day"""
    for i in range(61 + int(r.integers(STEP)), len(b5.days) - 1, STEP):
        row, last, cur = dpos[int(b5.days[i])], day0[i + 1], {}
        for tf, lv in sets.items():
            k = np.searchsorted(lv.end, last if tf in E.MINUTES else row + 1, 'right') - 1
            if k >= 0:
                cur[tf] = lv.M[k]
        A, p0 = sets['D'].atr[row], bd.c[row]
        p, t, f, _ = E.stack(cur)
        q = np.abs(p - p0) < 4 * A
        if not A > 0 or q.sum() < 5:
            continue
        z = E.zones(p[q], t[q], f[q], A, DRAWS, int(r.integers(1 << 30)))
        edge = np.where(z.hi < p0, z.hi, np.where(z.lo > p0, z.lo, np.nan))
        ok = np.abs(edge - p0) < 3 * A
        if not ok.any():
            continue
        edge = edge[ok]
        fake = edge + r.choice([-1, 1], len(edge)) * r.uniform(.25, .75, len(edge)) * A
        end = day0[i + 2] if i + 2 < len(day0) else len(b5.c)
        for kind, P in enumerate((edge, fake)):
            _, m, j, sd = touches(b5, np.array([last]), np.array([end]), P[None], np.array([p0]), np.array([A]))
            if len(m):
                res = race(b5, j, P[m], sd, np.full(len(m), A), HORIZON['D'], BACK['D'])
                for name, v in (('final', z.score), ('raw', z.raw), ('logic', z.logic), ('tfs', z.tfs)):
                    g = np.searchsorted(BINS[name], v[ok][m], 'right') - 1
                    add(zon[name], (g, np.full(len(m), kind), m5[j]), res)


def hash_of(s):
    h = 7
    for c in s:
        h = (h * 131 + ord(c)) % (1 << 31)
    return h


# ---------------------------------------------------------------- answers
def rate(x):
    """x[..., month, stats] -> turn rate % over the decided events"""
    d = x[..., 1].sum(-1) + x[..., 2].sum(-1)
    return 100 * x[..., 1].sum(-1) / np.maximum(d, 1)


def edge(real, fake):
    """(difference of the turn rate in % points, t value with months as the unit, events)"""
    a, b = real[:, 1] + real[:, 2], fake[:, 1] + fake[:, 2]
    if a.sum() < 30 or b.sum() < 30:
        return np.nan, np.nan, int(real[:, 0].sum())
    d = real[:, 1].sum() / a.sum() - fake[:, 1].sum() / b.sum()
    infl = (real[:, 1] - a * real[:, 1].sum() / a.sum()) / a.sum() - (fake[:, 1] - b * fake[:, 1].sum() / b.sum()) / b.sum()
    k = (a + b > 0).sum()
    se = np.sqrt((infl ** 2).sum() * k / max(k - 1, 1))
    return 100 * d, d / se if se > 0 else np.nan, int(real[:, 0].sum())


def run(folder, out):
    px = data.daily(data.ex_dates())
    jobs = [(s, r, folder) for s, r in sorted(px.items())]
    lev, zon, per, names = 0, None, [], []
    t0 = dt.datetime.now()
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        for i, (s, a, z) in enumerate(ex.map(test_script, jobs, chunksize=2)):
            lev = lev + a
            zon = z if zon is None else {k: zon[k] + z[k] for k in zon}
            per.append(a.sum((3, 4)).astype('f4'))
            names.append(s)
            if i % 25 == 0:
                print(i, s, str(dt.datetime.now() - t0)[:7], flush=True)
    np.savez_compressed(out, lev=lev.astype('f4'), per=np.stack(per), names=names, **{'z_' + k: v for k, v in zon.items()})


if __name__ == '__main__':
    if sys.argv[1] == 'run':
        run(sys.argv[2], sys.argv[3])
    else:
        import report
        report.show(sys.argv[2])
