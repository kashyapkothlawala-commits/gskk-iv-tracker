"""GSKK MTF SMART PIVOT ENGINE: the common 5-minute candles that every intraday timeframe is made from.

One folder per calendar quarter (mtf5m/2026Q4/RELIANCE.x), one small file per script. Private: the files live in the
'owner' bucket of Supabase as mtf5m/2026Q4.tar; the GitHub cache is only a faster copy.

  python mtf/bars.py history <folder> <minutes>   every quarter since January 2021, newest first; carries on where it stopped
  python mtf/bars.py today <folder>               only the days that are missing in the running quarter (after the market)

A file holds days[n] (yyyymmdd) and x[n, 75, 5]: open, high, low, close in paise and the volume of the candles
09:15 ... 15:25 as Angel One gave them (not adjusted for splits); -1 = no candle. A file without days: not listed yet.
"""
import datetime as dt
import io
import lzma
import os
import sys
import tarfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'collector'))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BARS, FIRST = 75, dt.date(2021, 1, 1)
STORE = 'mtf5m/'
URL = '/rest/secure/angelbroking/historical/v1/getCandleData'


def quarter(d):
    return '%dQ%d' % (d.year, (d.month + 2) // 3)


def span(q):
    y, k = int(q[:4]), int(q[5])
    a = dt.date(y, 3 * k - 2, 1)
    return a, (a + dt.timedelta(days=95)).replace(day=1) - dt.timedelta(days=1)


def quarters(today):
    out, d = [], today
    while d >= FIRST:
        out.append(quarter(d))
        d = span(out[-1])[0] - dt.timedelta(days=1)
    return out


def fname(s):
    return s.replace('&', '_') + '.x'


# ---------------------------------------------------------------- one file
def pack(days, x):
    """prices as steps from the candle before: about 450 bytes a day"""
    x = np.asarray(x, 'i8').reshape(-1, 5)
    ok = x[:, 3] >= 0
    y = x[ok].copy()
    if len(y):
        pc = np.r_[0, y[:-1, 3]]
        o, h, l, c = y[:, 0].copy(), y[:, 1].copy(), y[:, 2].copy(), y[:, 3].copy()
        y[:, 0], y[:, 1], y[:, 2], y[:, 3] = o - pc, h - np.maximum(o, c), np.minimum(o, c) - l, c - o
    head = np.array([len(days)], 'i4').tobytes() + np.asarray(days, 'i4').tobytes() + np.packbits(ok).tobytes()
    return lzma.compress(head + np.ascontiguousarray(y.T).view('u1').reshape(-1, 8).T.tobytes(), preset=6)


def unpack(b):
    b = lzma.decompress(b)
    n = int(np.frombuffer(b, 'i4', 1)[0])
    days = np.frombuffer(b, 'i4', n, 4)
    m = (n * BARS + 7) // 8
    ok = np.unpackbits(np.frombuffer(b, 'u1', m, 4 + 4 * n))[:n * BARS].astype(bool)
    k = int(ok.sum())
    y = np.frombuffer(b, 'u1', k * 5 * 8, 4 + 4 * n + m).reshape(8, -1).T.copy().view('i8').reshape(5, k).T
    x = np.full((n * BARS, 5), -1, 'i8')
    if k:
        pc_o = y[:, 0] + y[:, 3]                       # close - close before
        c = np.cumsum(pc_o)
        o = c - y[:, 3]
        x[ok] = np.c_[o, np.maximum(o, c) + y[:, 1], np.minimum(o, c) - y[:, 2], c, y[:, 4]]
    return days, x.reshape(n, BARS, 5)


def read(path):
    with open(path, 'rb') as f:
        return unpack(f.read())


def write(path, days, x):
    with open(path + '.tmp', 'wb') as f:
        f.write(pack(days, x))
    os.replace(path + '.tmp', path)


def from_rows(rows):
    """Angel candles -> days, x"""
    by = {}
    for r in rows:
        i = (int(r[0][11:13]) * 60 + int(r[0][14:16]) - 555) // 5
        if 0 <= i < BARS and r[4]:
            o, h, l, c = (round(100 * v) for v in r[1:5])
            by.setdefault(int(r[0][:10].replace('-', '')), np.full((BARS, 5), -1, 'i8'))[i] = (
                o, max(o, h, l, c), min(o, h, l, c), c, int(r[5] or 0))
    d = sorted(by)
    return np.array(d, 'i4'), (np.stack([by[k] for k in d]) if d else np.empty((0, BARS, 5), 'i8'))


def load(folder, s, since=None):
    """all quarters of one script, oldest first"""
    D, X = [], []
    for q in sorted(os.listdir(folder)):
        p = os.path.join(folder, q, fname(s))
        if os.path.exists(p) and (since is None or span(q)[1] >= since):
            d, x = read(p)
            if len(d):
                D.append(d)
                X.append(x)
    return (np.concatenate(D), np.concatenate(X)) if D else (np.empty(0, 'i4'), np.empty((0, BARS, 5), 'i8'))


# ---------------------------------------------------------------- private storage
def bucket():
    from paper_calls import storage
    return storage()


def pull(b, folder, qs):
    """quarters that are not in the folder"""
    have = {f['name'] for f in b.list(STORE.rstrip('/'), {'limit': 1000})}
    for q in qs:
        if not os.path.isdir(os.path.join(folder, q)) and q + '.tar' in have:
            with tarfile.open(fileobj=io.BytesIO(b.download(STORE + q + '.tar'))) as t:
                t.extractall(os.path.join(folder, q), filter='data')


def push(b, folder, q):
    f = io.BytesIO()
    with tarfile.open(fileobj=f, mode='w') as t:
        d = os.path.join(folder, q)
        for n in sorted(os.listdir(d)):
            if n.endswith('.x'):
                t.add(os.path.join(d, n), n)
    b.upload(STORE + q + '.tar', f.getvalue(), {'content-type': 'application/x-tar', 'upsert': 'true', 'cache-control': '0'})
    print('saved', q, len(f.getvalue()) // 1024, 'KB', flush=True)


# ---------------------------------------------------------------- Angel One
def scripts():
    """{symbol: token}: F&O stocks and the NSE indexes that have options"""
    from fetch_iv import load_master
    import bse
    fo = set(bse.fo_names())
    return {s: t for s, t in sorted(load_master()[2].items()) if t and (s in fo or t.startswith('999'))}


class Candles:
    def __init__(self, minutes):
        from fetch_iv import Angel
        self.api, self.end = Angel(), time.time() + 60 * minutes
        self.api.login()
        self.gap, self.good, self.calls, self.bad, self.t0 = 2.5, 0, 0, 0, time.time()

    def get(self, token, a, b):
        """rows; [] = Angel said "no data" three times; None = no answer, ask again in the next run"""
        empty = 0
        for i in range(7):
            if time.time() > self.end:
                raise TimeoutError
            self.api.pace('candle', self.gap)
            self.calls += 1
            r = self.api.post(URL, {'exchange': 'NSE', 'symboltoken': token, 'interval': 'FIVE_MINUTE',
                                    'fromdate': a.strftime('%Y-%m-%d 09:15'), 'todate': b.strftime('%Y-%m-%d 15:30')}, tries=1)
            if r.get('status'):
                if r.get('data'):
                    self.good += 1
                    if self.good >= 15:
                        self.gap, self.good = max(1.5, self.gap * 0.9), 0
                    return r['data']
                empty += 1
                if empty == 3:
                    return []
                time.sleep(1)
                continue
            self.bad += 1
            if 'token' in str(r.get('message', '')).lower() and 'invalid' in str(r.get('message', '')).lower():
                self.api.login()                      # a long run outlives the login
            self.gap, self.good = min(4.5, self.gap * 1.15), 0
            time.sleep(2 + 2 * i)
        return None


def history(folder, minutes):
    today = dt.datetime.now(IST).date()
    qs, b, toks = quarters(today), bucket(), scripts()
    pull(b, folder, qs)
    c, gone = Candles(minutes), set()
    try:
        for q in qs:
            d, new = os.path.join(folder, q), 0
            os.makedirs(d, exist_ok=True)
            a, e = span(q)
            try:
                for s, t in toks.items():
                    p = os.path.join(d, fname(s))
                    if os.path.exists(p):
                        if os.path.getsize(p) < 120 and not len(read(p)[0]) and e < today:
                            gone.add(s)
                        continue
                    if s in gone:
                        write(p, [], np.empty((0, BARS, 5)))
                        continue
                    rows = c.get(t, a, min(e, today))
                    if rows is None:
                        continue
                    days, x = from_rows(rows)
                    if not len(days):
                        if e >= today:                 # the quarter has just begun
                            continue
                        gone.add(s)
                    write(p, days, x)
                    new += 1
            finally:
                if new:
                    push(b, folder, q)
                print(q, len(os.listdir(d)), 'of', len(toks), 'scripts,', c.calls, 'calls,', c.bad, 'refused,',
                      round((time.time() - c.t0) / 60), 'min, gap %.1f' % c.gap, flush=True)
    except TimeoutError:
        print('time is up, the next run gets the rest')


def today(folder, minutes=35):
    now = dt.datetime.now(IST)
    day = now.date() if now.hour * 60 + now.minute >= 15 * 60 + 40 else now.date() - dt.timedelta(days=1)
    b, toks = bucket(), scripts()
    qs = quarters(day)[:5]
    pull(b, folder, qs)
    c, touched = Candles(minutes), set()
    try:
        for s, t in toks.items():
            last = max((int(read(p)[0][-1]) for p in (os.path.join(folder, q, fname(s)) for q in qs)
                        if os.path.exists(p) and len(read(p)[0])), default=0)
            a = (dt.datetime.strptime(str(last), '%Y%m%d').date() + dt.timedelta(days=1)) if last else day - dt.timedelta(days=90)
            while a <= day and a.weekday() > 4:
                a += dt.timedelta(days=1)
            if a > day:
                continue
            days, x = from_rows(c.get(t, max(a, day - dt.timedelta(days=90)), day) or [])
            for q in {quarter(dt.datetime.strptime(str(d), '%Y%m%d').date()) for d in days.tolist()}:
                ok = np.array([quarter(dt.datetime.strptime(str(d), '%Y%m%d').date()) == q for d in days.tolist()])
                p = os.path.join(folder, q, fname(s))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                od, ox = read(p) if os.path.exists(p) else (np.empty(0, 'i4'), np.empty((0, BARS, 5), 'i8'))
                keep = ~np.isin(days[ok], od)
                write(p, np.r_[od, days[ok][keep]], np.concatenate([ox, x[ok][keep]]))
                touched.add(q)
    except TimeoutError:
        print('time is up, the next run gets the rest')
    for q in sorted(touched):
        push(b, folder, q)
    print('today:', c.calls, 'calls,', c.bad, 'refused,', round(time.time() - c.t0), 's')


if __name__ == '__main__':
    os.makedirs(sys.argv[2], exist_ok=True)
    if sys.argv[1] == 'pull':                            # every stored quarter that is not in the folder yet (backtest)
        pull(bucket(), sys.argv[2], quarters(dt.datetime.now(IST).date()))
    elif sys.argv[1] == 'history':
        history(sys.argv[2], float(sys.argv[3]))
    else:
        today(sys.argv[2])
