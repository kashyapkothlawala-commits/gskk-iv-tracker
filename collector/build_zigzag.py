"""Data for the Zigzag (long gamma) scanner page: docs/data/zigzag.json

For every F&O script it packs the last DAYS daily candles, the hourly spot readings of the
live IV collector (when they exist) and the latest ATM IV / straddle. The page itself
replays the price path with the chosen hedge step (default 1.5 %) and counts how many
times a long-gamma position would have re-hedged its delta and how often the move
reversed (zigzag). Keeping the maths in the browser lets the user change the step.

Run after build_summary.py (daily workflow and after every IV run).
All numbers are past movement, not a prediction or advice.
"""
import datetime as dt
import glob
import json
import os

from build_analytics import in_fo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'docs', 'data')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAYS = 41          # 40 days of moves need 41 closes
HOURLY_DAYS = 10   # hourly spot readings kept per script


def load(path):
    with open(path) as f:
        return json.load(f)


def main():
    syms, use = {}, in_fo()
    for p in glob.glob(os.path.join(DATA, 'px', '*.json')):
        d = load(p)
        rows = [r for r in d.get('d', []) if r[4]]
        if len(rows) >= 3 and use(d['symbol']):
            syms[d['symbol']] = {'s': d['symbol'], 'd': [r[:5] for r in rows[-DAYS:]]}
    for p in glob.glob(os.path.join(DATA, 'sym', '*.json')):
        d = load(p)
        s = d.get('symbol')
        if s not in syms:
            continue
        out = syms[s]
        iv = d.get('iv') or []
        if iv:
            out['iv'], out['ivt'] = iv[-1][1], iv[-1][0]
        if d.get('st'):
            out['st'] = d['st'][-1][1]
        pts = d.get('px') or []
        if pts:
            keep = sorted({t[:10] for t, _ in pts})[-HOURLY_DAYS:]
            # hourly prices saved before a split / bonus are in old shares: same scale as that day's candle
            close, day_last = {r[0]: r[4] for r in out['d']}, {t[:10]: v for t, v in pts}
            k = {x: close[x] / day_last[x] for x in keep if close.get(x) and day_last[x]}
            k = {x: v for x, v in k.items() if not 0.7 < v < 1 / 0.7}
            out['h'] = [[t, round(v * k.get(t[:10], 1), 2)] for t, v in pts if t[:10] >= keep[0]]
    # upcoming result date and expiry from the scanner (if built)
    sc = os.path.join(DATA, 'scanner.json')
    if os.path.exists(sc):
        for r in load(sc).get('rows', []):
            if r['s'] in syms:
                syms[r['s']].update({k: r.get(k) for k in ('ivr', 'dte', 'res', 'sta') if r.get(k) is not None})
    rows = sorted(syms.values(), key=lambda r: r['s'])
    last = max((r['d'][-1][0] for r in rows), default=None)
    with open(os.path.join(DATA, 'zigzag.json'), 'w') as f:
        json.dump({'built': dt.datetime.now(IST).strftime('%Y-%m-%d %H:%M'), 'last': last, 'rows': rows},
                  f, separators=(',', ':'))
    print('zigzag scripts', len(rows))


if __name__ == '__main__':
    main()
