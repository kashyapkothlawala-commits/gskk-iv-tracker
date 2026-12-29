"""IV Cycle, a part of docs/ganndates.html: on which dates the IV of a script fell or rose in most of the past years.

build_history.py calls save() when it packs everything (once a month, or by hand with "full"). The page works out every
week and every year in the browser, so the files need no daily refresh. Private bucket 'owner', "W.D. Gann Levels" right, as the page:
  iv_cycle.json  {"v": version, "asof", "n"}
  iv_cycle.bin   gzip: uint32 length of the JSON head, the head {"days": [...], "s": [[script, first day, days,
                         [result days]], ...]} (days as numbers in "days", result days as days since 1970), then int16
                         blocks: every script's HELD, then every script's OLD, in 0.1 IV points. NONE = no IV.

IV of two different expiries must not be compared: the next month's IV is often higher or lower just because it is
another month (or holds a result). So one expiry is held, the one the website shows as the main IV:
  OLD[t]  = the IV on day t of the expiry held since the day before
  HELD[t] = the IV on day t of the expiry held from now on (the same number, except on a day the month is switched)
Change of day t = OLD[t] / last HELD. HELD without OLD = the old expiry had no IV that day, so nothing is
counted across that day.
"""
import datetime as dt
import gzip
import json
import struct
import time

import numpy as np

NONE = -32768
YEARS = 16                      # the last 15 years are used; one more for periods over the new year


def hold(days, after):
    """(HELD, OLD) of one script. days = its rows of build_history.series(), after = {expiry: the next one}"""
    D, M, E, IV1, IV2 = 0, 6, 13, 7, 10         # places in build_history.FIELDS
    held, old, at = [], [], None
    for x in days:
        e2 = after.get(x[E], 'next')
        iv = {x[E]: x[IV1], e2: x[IV2]}
        o = h = iv.get(at) if at else None
        main = e2 if x[M] == 2 else x[E]
        if main != at and iv.get(main):
            at, h = main, iv[main]
        held.append(h or None)
        old.append(o or None)
    return held, old


def pack(data, results=None):
    """(gzip file, head) from {script: rows of series()}, only scripts that are in F&O now"""
    end = max(v[-1][0] for v in data.values())
    first = '%d-01-01' % (int(end[:4]) - YEARS)
    exp = sorted({x[13] for v in data.values() for x in v if x[13]})
    after = dict(zip(exp, exp[1:]))
    data = {s: v for s, v in sorted(data.items()) if v[-1][0] == end}
    days = sorted({x[0] for v in data.values() for x in v if x[0] >= first})
    pos = {d: i for i, d in enumerate(days)}
    epoch = dt.date(1970, 1, 1)
    head, blocks = {'days': days, 's': []}, ([], [])
    for s, v in data.items():
        cols = hold(v, after)
        keep = [i for i, x in enumerate(v) if x[0] >= first]
        a, n = pos[v[keep[0]][0]], pos[end] - pos[v[keep[0]][0]] + 1
        idx = np.array([pos[v[i][0]] - a for i in keep])
        for b, c in zip(blocks, cols):
            q = np.full(n, NONE, dtype='<i2')
            q[idx] = [NONE if c[i] is None else min(32767, round(c[i] * 10)) for i in keep]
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


def save(store, data, index):
    blob, head = pack(data, result_days(index))
    store.put('iv_cycle.bin', blob)
    store.put('iv_cycle.json', json.dumps({'v': int(time.time()), 'asof': head['days'][-1], 'n': len(head['s'])}).encode())
    store.drop(['history/iv_cycle.bin', 'history/iv_cycle.json'])     # their first place, open to the History right
    print('iv cycle: %d scripts, %s to %s, %.1f MB' % (len(head['s']), head['days'][0], head['days'][-1], len(blob) / 1e6))
