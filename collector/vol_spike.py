"""Volume Spiker: each F&O stock's traded volume against its own normal pace.

Fed by the Market Eye loops (live_feed.py on GitHub, live_stream.py on the always-on server) with the day's
running volume of every stock; written to docs/data/live_vol.json together with the price list (every ~2 min).

Per stock:
  w5 / w15   shares traded in the last 5 / 15 minutes (difference of the running volume)
  r5 / r15   that pace ÷ the 20-day average pace (20-day average daily volume ÷ 375 market minutes)
  rd         volume so far today ÷ what an average day has traded by this time of day
  p5         price change % in the same 5 minutes
A split / bonus on its ex-date multiplies today's share count; the 20-day average is scaled by the same factor.
"""
import time

DAY_MIN = 375          # 09:15 - 15:30
KEEP = 20 * 60         # seconds of samples kept per stock
GAP = 25               # at most one sample per stock every GAP seconds


def avg_volume(px, n=20, today=None):
    """{symbol: average daily volume of the last n days before today} from daily candles [d, o, h, l, c, v]"""
    out = {}
    for s, rows in (px or {}).items():
        vs = [r[5] for r in rows if len(r) > 5 and r[5] and (today is None or r[0] < today)][-n:]
        if len(vs) >= 5:
            out[s] = sum(vs) / len(vs)
    return out


class VolSpike:
    def __init__(self, px, today):
        self.day = today.isoformat()
        self.avg = avg_volume(px, today=self.day)
        self.h = {}        # symbol -> [(unix time, running volume, ltp)]

    def add(self, vols, prices=None, t=None):
        """vols: {symbol: running volume today}; prices: {symbol: ltp}"""
        t = t or time.time()
        prices = prices or {}
        for s, v in vols.items():
            if not v:
                continue
            h = self.h.setdefault(s, [])
            if h and (t - h[-1][0] < GAP or v < h[-1][1]):
                continue
            h.append((t, v, prices.get(s)))
            while h and t - h[0][0] > KEEP:
                h.pop(0)

    @staticmethod
    def _ago(h, secs):
        """the oldest sample not older than secs before the newest one"""
        t = h[-1][0]
        for x in h:
            if t - x[0] <= secs + GAP:
                return x
        return h[0]

    def dump(self, now, adj=None):
        adj = adj or {}
        mins = max(1, min(DAY_MIN, (now.hour * 60 + now.minute) - (9 * 60 + 15)))
        rows = []
        for s, h in self.h.items():
            avg = self.avg.get(s)
            if not h or not avg:
                continue
            avg *= adj.get(s) or 1
            pace = avg / DAY_MIN
            t1, v1, p1 = h[-1]
            r = {'s': s, 'l': p1, 'v': int(v1), 'avg': int(avg), 'rd': round(v1 / (pace * mins), 2)}
            for w in (5, 15):
                t0, v0, p0 = self._ago(h, w * 60)
                span = (t1 - t0) / 60
                if span >= w * 0.6:
                    r['w%d' % w] = int(v1 - v0)
                    r['r%d' % w] = round((v1 - v0) / span / pace, 2)
                    if w == 5 and p0 and p1:
                        r['p5'] = round((p1 / p0 - 1) * 100, 2)
            rows.append(r)
        return {'t': now.strftime('%Y-%m-%d %H:%M:%S'), 'day': self.day, 'rows': rows}
