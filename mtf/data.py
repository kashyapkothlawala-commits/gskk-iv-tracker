"""one script ready for the engine: daily candles in today's shares, 5-minute candles on the same scale"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(ROOT, 'collector')]
import bars  # noqa: E402
import engine as E  # noqa: E402

PX = os.path.join(ROOT, 'docs', 'data', 'px')
INDEX = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'SENSEX', 'BANKEX'}


def ex_dates():
    from build_timecycle import load_breaks
    out = {}
    for s, d in load_breaks():
        out.setdefault(s, set()).add(d)
    return out


def daily(ex):
    """{script: [(date, o, h, l, c, v)]} of the scripts that are in F&O now"""
    from build_analytics import in_fo
    from build_trapcheck import clean
    use, out = in_fo(), {}
    for p in glob.glob(os.path.join(PX, '*.json')):
        with open(p) as f:
            j = json.load(f)
        s = j.get('symbol') or os.path.basename(p)[:-5]
        rows = [r for r in j['d'] if r[4]]
        if not (use(s) or s in INDEX) or len(rows) < 60:
            continue
        fix = clean(rows, ex.get(s, ()))
        out[s] = [(*c, (r[5] or 0) * r[4] / c[4] if len(r) > 5 else 0) for c, r in zip(fix, rows)]
    return out


def script(s, rows, folder, since=None):
    d, x = bars.load(folder, s, since)
    return E.intraday(d, x, rows, s in INDEX) if len(d) else None, E.day_base(rows)
