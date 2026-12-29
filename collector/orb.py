"""Opening range (09:15-09:30) of every F&O stock and its first break of the day, for the Trade Planner page.

Fed with the same prices as the Market Eye, by whichever program is watching them (live_feed.py on GitHub or
live_stream.py on the always-on server). -> orb.json in the private bucket 'owner':
  {day, t, r: {symbol: [high, low]}, b: {symbol: [side 1 / -1, 'HH:MM', price seen]}}

The day's high and low just before 09:30 are the opening range. When the program was not watching at that time, or a
stock is missing, the range and the first break come from Angel One's 5-minute candles instead. No order is placed.
"""
import json
import threading

FILE = 'orb.json'
OPEN, END, LAST = 9 * 60 + 15, 9 * 60 + 30, 15 * 60 + 31
SURE = END * 60 - 45        # prices seen after 09:29:15: the range is complete


def from_candles(rows, now_min):
    """5-minute candles of today -> (range, first break or None); None while the first three are not all there"""
    c = {int(r[0][11:13]) * 60 + int(r[0][14:16]): r for r in rows}
    first = [c.get(OPEN + 5 * i) for i in range(3)]
    if None in first or now_min < END:
        return None
    hi, lo = max(r[2] for r in first), min(r[3] for r in first)
    for m in sorted(k for k in c if k >= END):
        o, h, l = c[m][1:4]
        up, dn = h > hi, l < lo
        if up or dn:
            side = 1 if up and not dn else -1 if dn and not up else (1 if c[m][4] >= o else -1)
            return [hi, lo], [side, '%02d:%02d' % divmod(m, 60), hi if side > 0 else lo]
    return [hi, lo], None


class Orb:
    def __init__(self, today, dry=False):
        self.day, self.dry = today.isoformat(), dry
        self.r, self.b = {}, {}
        self.seen = 0               # second of the day of the last prices before 09:30
        self.box = None
        self.job = None
        self.tries = 0
        self.saved = None
        if not dry:
            try:
                old = json.loads(self.store().download(FILE))
                if old.get('day') == self.day:       # a restarted run, or the other program watched until now
                    self.r, self.b = old['r'], old['b']
                    self.seen = SURE if self.r else 0
            except Exception:  # noqa: BLE001        # no file yet
                pass

    def store(self):
        if self.box is None:
            from paper_calls import storage
            self.box = storage()
            if self.box is None:
                raise RuntimeError('no Supabase secrets')
        return self.box

    def note(self, quotes, now):
        """quotes: {symbol: (ltp, open, high of the day, low of the day, previous close)}"""
        m = now.hour * 60 + now.minute
        if OPEN <= m < END:
            self.seen = m * 60 + now.second
            for s, q in quotes.items():
                if q[1] > 0 and q[2] >= q[3] > 0:
                    self.r[s] = [q[2], q[3]]
        elif END <= m <= LAST:
            if self.seen < SURE and self.r:          # stopped watching before the range was complete
                self.r, self.b = {}, {}
            for s, q in quotes.items():
                r = self.r.get(s)
                if r and s not in self.b:
                    up, dn = q[2] > r[0], q[3] < r[1]
                    if up or dn:
                        side = 1 if up and not dn else -1 if dn and not up else (1 if q[0] >= (r[0] + r[1]) / 2 else -1)
                        self.b[s] = [side, now.strftime('%H:%M'), q[0]]

    def fill(self, api, tokens, now):
        """get the ranges that are missing after 09:30 from candles, in its own thread, three times a day at most.
        tokens: {token: symbol}"""
        m = now.hour * 60 + now.minute
        miss = {t: s for t, s in tokens.items() if s not in self.r}
        if not (END + 1 <= m <= LAST) or not miss or self.tries >= 3 or api is None or (self.job and self.job.is_alive()):
            return
        self.tries += 1

        def work():
            for t, s in sorted(miss.items(), key=lambda x: x[1]):
                try:
                    api.pace('candle', 0.5)
                    j = api.post('/rest/secure/angelbroking/historical/v1/getCandleData', {
                        'exchange': 'NSE', 'symboltoken': t, 'interval': 'FIVE_MINUTE',
                        'fromdate': self.day + ' 09:15', 'todate': now.strftime('%Y-%m-%d %H:%M')}, tries=2)
                    got = from_candles(j.get('data') or [], m)
                except Exception:  # noqa: BLE001
                    continue
                if got:
                    if got[1]:
                        self.b.setdefault(s, got[1])
                    self.r[s] = got[0]
        self.job = threading.Thread(target=work, daemon=True)
        self.job.start()

    def save(self, now):
        """upload when something changed; nothing before 09:30"""
        if now.hour * 60 + now.minute < END or not self.r or self.dry:
            return
        r, b = dict(self.r), dict(self.b)
        if (len(r), len(b)) == self.saved:
            return
        blob = json.dumps({'day': self.day, 't': now.strftime('%Y-%m-%d %H:%M'), 'r': r, 'b': b}, separators=(',', ':')).encode()
        self.store().upload(FILE, blob, {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})
        self.saved = (len(r), len(b))
