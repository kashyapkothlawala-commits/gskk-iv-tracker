"""IV Cycle, a part of docs/ganndates.html: on which dates the IV of a script fell or rose in most of the past years.

build_history.py calls save() when it packs everything (once a month, or by hand with "full"). The page works out every
week and every year in the browser, so the files need no daily refresh. Private bucket 'owner', "W.D. Gann Levels" right, as the page:
  iv_cycle.json  {"v": version, "asof", "n", "fmt": 2}
  iv_cycle.bin   gzip: uint32 length of the JSON head, the head {"days": [...], "m": [month of the running expiry per day],
                 "l": [trading days left to it], "s": [[script, first day, days, [result days]], ...]} (first day as a place in
                 "days", result days as days since 1970), then int16 blocks: every script's IV of the running month, then
                 every script's IV of the next month, in 0.1 IV points. NONE = no IV that can be trusted.

What counts as the change of IV between two closes (change() here, change() on the page: keep the two the same):
the SAME expiry on both days, first the one that is the main expiry on the last day, else the one of the first day. When no
expiry has an IV on both days, the first is followed to a day in between that has both, and the second from there.
Not used, because the number is not real enough to compare (clean()):
  - the running month with 3 or fewer trading days left: its IV jumps two to three times as much from day to day
  - an IV worked out from only the call or only the put
  - one day that jumps 25 %+ away and is back the next day
  - the 20 trading days before a demerger: the old contracts end on that day and their prices give a wrong IV
"""
import datetime as dt
import gzip
import json
import struct
import time

import numpy as np

NONE = -32768
YEARS = 16                      # the last 15 years are used; one more for periods over the new year
SWITCH, LAST = 5, 3             # the next month is the main one from here (as in build_history.py); no IV of this month from here


DEMERGED = {('ITC', '2025-01-06'), ('SIEMENS', '2025-04-07'), ('VEDL', '2026-04-30'), ('ABB', '2019-12-20')}    # not seen by the rule in demergers()


def month(e):
    """number of an expiry's month. Expiry dates move by a day for holidays, so the date is no name for a contract"""
    return int(e[:4]) * 12 + int(e[5:7]) if e else 0


def calendar(by):
    """{day: (month of the running expiry, trading days left to it)} from {script: raw lines of history_days.py}"""
    exp = {}
    for rows in by.values():
        for r in rows:
            if r['e1']:
                exp[r['d']] = r['e1']
    days = sorted(exp)
    pos = {d: i for i, d in enumerate(days)}
    out = {}
    for d in days:
        e = exp[d]
        if e <= days[-1]:
            left = next((pos[x] for x in (e, *(str(dt.date.fromisoformat(e) - dt.timedelta(i)) for i in range(1, 6))) if x in pos), pos[d]) - pos[d]
        else:
            a = dt.date.fromisoformat(d)
            left = sum((a + dt.timedelta(i)).weekday() < 5 for i in range(1, (dt.date.fromisoformat(e) - a).days + 1))
        out[d] = month(e), max(0, left)
    return out


def demergers(rows, ex):
    """days on which the price left out a part of the company; ex = ex-dates of splits, bonuses, demergers and rights"""
    from build_history import ratio
    return [r['d'] for r in rows if (r['s'], r['d']) in DEMERGED or
            r['d'] in ex and r['pc'] and r['o'] and abs(r['o'] / (r['pc'] / ratio(r['pc'], r['o'])) - 1) > 0.08]


def clean(rows, cal, ex=()):
    """[(day, {month: IV})] of one script"""
    out = []
    for r in rows:
        m, left = cal[r['d']]
        iv = {}
        if month(r['e1']) == m and r['iv1'] and left > LAST and not r['x1']:
            iv[m] = r['iv1']
        if month(r['e2']) == m + 1 and r['iv2'] and not r['x2']:
            iv[m + 1] = r['iv2']
        out.append((r['d'], iv))
    bad = []
    for (_, a), (d, b), (_, c) in zip(out, out[1:], out[2:]):
        for m, v in b.items():
            p, n = a.get(m), c.get(m)
            if p and n and abs(p / n - 1) < 0.15 and abs(v / ((p + n) / 2) - 1) > 0.25:
                bad.append((b, m))
    for b, m in bad:
        del b[m]
    at = {d: i for i, (d, _) in enumerate(out)}
    for d in demergers(rows, ex):
        for _, iv in out[max(0, at[d] - 20):at[d]]:
            iv.clear()
    return out


def main_month(d, iv, cal):
    m, left = cal[d]
    return m + 1 if left <= LAST or left <= SWITCH and m + 1 in iv else m


def change(days, i, j, cal):
    """% change of IV from the close of day i to the close of day j, or None"""
    (d0, a), (d1, b) = days[i], days[j]
    m0, m1 = main_month(d0, a, cal), main_month(d1, b, cal)
    for m in (m1, m0):
        if m in a and m in b:
            return 100 * (b[m] / a[m] - 1)
    if m0 in a and m1 in b:
        for k in range(j - 1, i, -1):
            q = days[k][1]
            if m0 in q and m1 in q:
                return 100 * (q[m0] / a[m0] * b[m1] / q[m1] - 1)
    return None


def pack(by, results=None, ex=None):
    """(gzip file, head) from {script: raw lines, oldest first}, only scripts that are in F&O now. ex = {script: ex-dates}"""
    cal = calendar(by)
    end = max(cal)
    first = '%d-01-01' % (int(end[:4]) - YEARS)
    days = [d for d in sorted(cal) if d >= first]
    pos = {d: i for i, d in enumerate(days)}
    epoch = dt.date(1970, 1, 1)
    head, blocks = {'days': days, 'm': [cal[d][0] for d in days], 'l': [cal[d][1] for d in days], 's': []}, ([], [])
    for s, rows in sorted(by.items()):
        if rows[-1]['d'] != end:
            continue
        v = [x for x in clean(rows, cal, (ex or {}).get(s, ())) if x[0] >= first]
        a, n = pos[v[0][0]], pos[end] - pos[v[0][0]] + 1
        for k, b in enumerate(blocks):
            q = np.full(n, NONE, dtype='<i2')
            for d, iv in v:
                x = iv.get(cal[d][0] + k)
                if x:
                    q[pos[d] - a] = min(32767, round(x * 10))
            b.append(q)
        res = [(d - epoch).days for d in (results or {}).get(s, ()) if d.isoformat() >= first]
        head['s'].append([s, a, n, res])
    h = json.dumps(head, separators=(',', ':')).encode()
    h += b' ' * (-(4 + len(h)) % 2)             # the numbers start at an even byte
    raw = struct.pack('<I', len(h)) + h + b''.join(q.tobytes() for b in blocks for q in b)
    return gzip.compress(raw, 9, mtime=0), head


def result_days(index):
    """{script: [result days]}, with the results under its old names"""
    from build_analytics import load_results
    res = load_results(dt.date.today())
    return {s: sorted({d for n in [s] + x['old'] for d, _ in res.get(n, ())}) for s, x in index.items()}


def save(store, by, index, ex):
    blob, head = pack(by, result_days(index), ex)
    store.put('iv_cycle.bin', blob)
    store.put('iv_cycle.json', json.dumps({'v': int(time.time()), 'asof': head['days'][-1], 'n': len(head['s']), 'fmt': 2}).encode())
    print('iv cycle: %d scripts, %s to %s, %.1f MB' % (len(head['s']), head['days'][0], head['days'][-1], len(blob) / 1e6))
