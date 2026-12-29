"""Market Eye in real time, for a small always-on server (Oracle Cloud Always Free, see server/README.md).

Angel One's price WebSocket sends every tick of every F&O stock. Once a second the new prices go through the same
Market Eye rules as live_feed.py (new day / week / month / 52-week highs and lows, pivots, Open = High / Low), and
the new events + changed prices go to every open website over a WebSocket (wss://<tunnel>/ws). The website shows
them within about a second.

The same files as before are also written to Supabase (live_eye_d.json every 20 s, the full files every 2 min),
so a page that cannot reach this server, and the GitHub run, keep working. live_eye_d.json carries the address of
this server ('ws') and the GitHub run (live_feed.py) leaves the prices to this server while that file is fresh.
If this server stops, the GitHub run takes over again by itself (prices every 20 s, as before).

Env (from /etc/gskk-live.env, written by .github/workflows/live-server.yml):
  ANGEL_API_KEY, ANGEL_CLIENT_CODE, ANGEL_PIN, ANGEL_TOTP_SECRET, SUPABASE_URL, SUPABASE_SECRET_KEY
  PORT (default 8080), TUNNEL_METRICS (cloudflared metrics address, default 127.0.0.1:20241), PUBLIC_WS (fixed address)
  FORCE=1  run outside market hours (test), DRY_RUN=1  save nothing to Supabase.
"""
import asyncio
import datetime as dt
import json
import os
import re
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import aiohttp
from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_feed as lf  # noqa: E402

ROOT = lf.ROOT
WS_URL = 'wss://smartapisocket.angelone.in/smart-stream'
PORT = int(os.environ.get('PORT', '8080'))
TUNNEL_METRICS = os.environ.get('TUNNEL_METRICS', '127.0.0.1:20241')
FORCE = bool(os.environ.get('FORCE'))
PUSH_GAP = 1.0          # new events + prices to the websites
DELTA_GAP = 20          # live_eye_d.json to Supabase (the fallback and the GitHub run's "server is alive" check)
START = 9 * 60 + 5      # log in at 09:05 IST
EYE_FROM, EYE_TO = 9 * 60 + 15, 15 * 60 + 31
STOP = 15 * 60 + 36
MAX_CLIENTS = 300
log = lf.log


def mins(now):
    return now.hour * 60 + now.minute


# ---------------------------------------------------------------- Angel WebSocket

def parse_tick(b):
    """Angel SmartStream binary packet (little endian, prices in paise) -> (token, exchange ms, ltp, open, high, low, close, volume)
    Quote mode (2): last traded qty @51, average price @59, volume traded today @67, open / high / low / close @91."""
    if len(b) < 123 or b[0] not in (2, 3):
        return None
    token = b[2:27].split(b'\x00', 1)[0].decode('ascii', 'ignore')
    ts, ltp = struct.unpack_from('<qq', b, 35)
    o, h, l, c = struct.unpack_from('<qqqq', b, 91)
    vol = struct.unpack_from('<q', b, 67)[0]
    return token, ts, ltp / 100, o / 100, h / 100, l / 100, c / 100, vol


class Feed:
    """keeps the newest quote of every token; reconnects by itself"""
    def __init__(self, api, tok2sym):
        self.api = api
        self.tok2sym = tok2sym
        self.q = {}             # symbol -> (ltp, open, high, low, prev close)
        self.vol = {}           # symbol -> volume traded today (Volume Spiker)
        self.changed = set()
        self.last_tick = 0
        self.last_ts = 0        # exchange time (ms) of the newest tick
        self.ticks = 0
        self.connected = False
        self.bearer = False     # Authorization header with or without 'Bearer ' (tried both)

    async def run(self, stop):
        tries = 0
        while not stop.is_set():
            try:
                await self.once(stop)
                tries = 0
            except Exception as ex:  # noqa: BLE001
                self.connected = False
                tries += 1
                log('angel ws:', repr(ex)[:200])
                if isinstance(ex, aiohttp.WSServerHandshakeError) and ex.status in (401, 403):
                    self.bearer = not self.bearer
                    if tries >= 4:          # the session itself is bad: log in again
                        await asyncio.get_running_loop().run_in_executor(None, self.api.login)
                        tries = 0
            if not stop.is_set():
                await asyncio.sleep(min(30, 2 * tries + 1))

    async def once(self, stop):
        jwt = self.api.jwt
        hdr = {'Authorization': ('Bearer ' + jwt) if self.bearer else jwt, 'x-api-key': self.api.key,
               'x-client-code': os.environ['ANGEL_CLIENT_CODE'], 'x-feed-token': self.api.feed_token or ''}
        async with aiohttp.ClientSession() as s:
            async with s.ws_connect(WS_URL, headers=hdr, heartbeat=10, timeout=20, max_msg_size=0) as ws:
                toks = sorted(self.tok2sym)
                await ws.send_str(json.dumps({'correlationID': 'gskkeye01', 'action': 1, 'params': {
                    'mode': 2, 'tokenList': [{'exchangeType': 1, 'tokens': toks}]}}))
                self.connected = True
                log('angel ws: connected, %d stocks' % len(toks))
                ping = time.time()
                while not stop.is_set():
                    try:
                        msg = await ws.receive(timeout=5)
                    except asyncio.TimeoutError:
                        msg = None
                    if time.time() - ping > 25:         # Angel also wants a text "ping"
                        ping = time.time()
                        await ws.send_str('ping')
                    if msg is None:
                        if time.time() - self.last_tick > 120 and self.ticks and EYE_FROM <= mins(lf.now_ist()) <= EYE_TO:
                            raise RuntimeError('no ticks for 2 minutes')
                        continue
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        t = parse_tick(msg.data)
                        if not t:
                            continue
                        sym = self.tok2sym.get(t[0])
                        if not sym or t[2] <= 0:
                            continue
                        self.q[sym] = t[2:7]
                        if t[7] > 0:
                            self.vol[sym] = t[7]
                        self.changed.add(sym)
                        self.last_tick = time.time()
                        self.last_ts = max(self.last_ts, t[1])
                        self.ticks += 1
                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        if msg.data != 'pong':
                            log('angel ws says:', msg.data[:200])
                    elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                        raise RuntimeError('closed %s' % ws.close_code)
        self.connected = False


# ---------------------------------------------------------------- website clients

class Hub:
    def __init__(self):
        self.clients = set()
        self.eye = None
        self.auth = {}          # access token -> (ok, until)
        sb = os.environ.get('SUPABASE_URL', '').rstrip('/')
        self.rpc = sb + '/rest/v1/rpc/has_access' if sb else ''
        self.pub = os.environ.get('SUPABASE_PUBLISHABLE_KEY') or self.config_key()

    @staticmethod
    def config_key():
        try:
            with open(os.path.join(ROOT, 'docs', 'config.js')) as f:
                m = re.search(r"SUPABASE_KEY:\s*'([^']+)'", f.read())
            return m.group(1) if m else ''
        except OSError:
            return ''

    async def allowed(self, http, token):
        """the same check as the storage rules: a signed-in member whose plan is active"""
        if not self.rpc:
            return True
        if not token:
            return False
        ok = self.auth.get(token)
        if ok and ok[1] > time.time():
            return ok[0]
        try:
            async with http.post(self.rpc, json={}, timeout=aiohttp.ClientTimeout(total=10),
                                 headers={'apikey': self.pub, 'Authorization': 'Bearer ' + token}) as r:
                res = r.status == 200 and (await r.json()) is True
        except Exception:  # noqa: BLE001
            return False
        if len(self.auth) > 2000:
            self.auth.clear()
        self.auth[token] = (res, time.time() + 600)
        return res

    def snap(self, now):
        e = self.eye
        if not e:
            return json.dumps({'k': 'wait', 't': now.strftime('%Y-%m-%d %H:%M:%S')})
        return json.dumps(dict(e.head(now), k='snap', ev=e.ev, q=e.q, live=1), separators=(',', ':'), ensure_ascii=False)

    async def send_all(self, text):
        dead = []
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_str(text), 5)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    async def ws(self, req):
        ws = web.WebSocketResponse(heartbeat=25, compress=True)
        await ws.prepare(req)
        if len(self.clients) >= MAX_CLIENTS or not await self.allowed(req.app['http'], req.query.get('t', '')):
            await ws.close(code=4001, message=b'not allowed')
            return ws
        await ws.send_str(self.snap(lf.now_ist()))
        self.clients.add(ws)
        try:
            async for _ in ws:      # the page sends nothing; this waits until it goes away
                pass
        finally:
            self.clients.discard(ws)
        return ws

    async def health(self, req):
        e = self.eye
        return web.json_response({'ok': True, 'clients': len(self.clients), 'day': e.day if e else None,
                                  'events': e.n if e else 0, 'stocks': len(e.q) if e else 0, 'url': req.app['state'].get('ws'),
                                  'ticks': req.app['state'].get('ticks', 0), 'time': lf.now_ist().strftime('%Y-%m-%d %H:%M:%S')})


async def tunnel_url(http):
    """the https address cloudflared got for this server (it changes when the tunnel restarts)"""
    if os.environ.get('PUBLIC_WS'):
        return os.environ['PUBLIC_WS']
    try:
        async with http.get('http://%s/quicktunnel' % TUNNEL_METRICS, timeout=aiohttp.ClientTimeout(total=5)) as r:
            host = (await r.json(content_type=None)).get('hostname')
        return 'wss://%s/ws' % host if host else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- one market day

def prepare(today):
    """log in, F&O tokens, yesterday's levels (blocking: runs in a thread)"""
    from fetch_iv import Angel, load_master
    api = Angel()
    api.login()
    if not api.feed_token:
        raise RuntimeError('Angel login gave no feed token')
    spot = load_master()[2]
    fo = set(lf.bse.fo_names())
    tok2sym = {t: n for n, t in spot.items() if t and not t.startswith('999') and n in fo}
    px = lf.load_px(sorted(fo), today)
    eye = lf.Eye(today)
    eye.lv = {s: v for s, v in ((s, lf.levels(rows, eye.day)) for s, rows in px.items()) if v}
    log('ready: %d stocks on the feed, levels for %d' % (len(tok2sym), len(eye.lv)))
    return api, tok2sym, eye, lf.VolSpike(px, today), lf.Orb(today, dry=lf.DRY_RUN)


async def market_day(app):
    hub, state, http = app['hub'], app['state'], app['http']
    loop = asyncio.get_running_loop()
    saver = ThreadPoolExecutor(1)       # Supabase uploads one after the other, never holding up the prices
    busy = {'f': None}

    def save_bg(*pairs):
        if busy['f'] and not busy['f'].done():
            return                      # the last upload is still going: skip this one
        busy['f'] = saver.submit(lambda: [lf.save(p, o) for p, o in pairs])

    now = lf.now_ist()
    api, tok2sym, eye, vspike, orb = await loop.run_in_executor(None, prepare, now.date())
    feed = Feed(api, tok2sym)
    stop = asyncio.Event()
    reader = asyncio.create_task(feed.run(stop))
    eye.src = 'Angel live'
    hub.eye = eye
    await hub.send_all(hub.snap(now))
    full_at = delta_at = url_at = 0
    holiday_checked = False
    try:
        while True:
            await asyncio.sleep(PUSH_GAP)
            now = lf.now_ist()
            m = mins(now)
            if m >= STOP and not FORCE:
                break
            if time.time() - url_at > 60:
                url_at = time.time()
                state['ws'] = await tunnel_url(http)
            state['ticks'] = feed.ticks
            if not holiday_checked and m >= 9 * 60 + 25 and not FORCE:
                holiday_checked = True
                last = dt.datetime.fromtimestamp(feed.last_ts / 1000, lf.IST).date() if feed.last_ts else None
                if last != now.date():
                    log('no prices from today by 09:25 (last tick %s): market holiday, nothing to watch' % last)
                    break
            ch = feed.changed
            feed.changed = set()
            n0 = eye.n
            if ch and (EYE_FROM <= m <= EYE_TO or FORCE):
                part = {s: feed.q[s] for s in ch}
                eye.update(part, now)
                orb.note(part, now)
            new = eye.ev[-(eye.n - n0):] if eye.n > n0 else []
            if ch or new or int(time.time()) % 5 == 0:
                await hub.send_all(json.dumps({'k': 'u', 't': now.strftime('%Y-%m-%d %H:%M:%S'), 'n': eye.n, 'day': eye.day,
                                               'ev': new, 'q': {s: eye.q[s] for s in ch if s in eye.q}},
                                              separators=(',', ':'), ensure_ascii=False))
            if feed.connected and time.time() - delta_at >= DELTA_GAP:
                delta_at = time.time()
                d = eye.delta(now)
                if state.get('ws'):
                    d['ws'] = state['ws']       # the website connects here; the GitHub run leaves the prices to this server
                pairs = [(lf.EYE_D, d)]
                try:        # Volume Spiker never holds up the Market Eye
                    vspike.add(feed.vol, {s: q[0] for s, q in feed.q.items()})
                except Exception as ex:  # noqa: BLE001
                    log('volume spiker:', repr(ex)[:120])
                if time.time() - full_at >= lf.FULL_GAP and eye.q:
                    full_at = time.time()
                    eye.ix = await loop.run_in_executor(None, lf.index_quotes, api) or eye.ix
                    pairs += [(lf.EYE, eye.dump(now)), (lf.EYE_Q, eye.prices(now)), (lf.EYE_ST, {'day': eye.day, 'st': eye.st})]
                    orb.fill(api, {t: s for t, s in tok2sym.items() if s in feed.q}, now)     # Trade Planner
                    try:
                        await loop.run_in_executor(None, orb.save, now)
                    except Exception as ex:  # noqa: BLE001
                        log('opening range:', repr(ex)[:120])
                    try:
                        if vspike.h:
                            pairs.append((lf.VOL, vspike.dump(now, eye.adj)))
                    except Exception as ex:  # noqa: BLE001
                        log('volume spiker:', repr(ex)[:120])
                save_bg(*pairs)
                log('eye: %d ticks, %d stocks, %d events today, %d websites' % (feed.ticks, len(feed.q), eye.n, len(hub.clients)))
    finally:
        stop.set()
        reader.cancel()
        now = lf.now_ist()
        if eye.q:
            await loop.run_in_executor(saver, lambda: [lf.save(lf.EYE, eye.dump(now)), lf.save(lf.EYE_Q, eye.prices(now)),
                                                       lf.save(lf.EYE_ST, {'day': eye.day, 'st': eye.st})])
        saver.shutdown(wait=False)
        log('market day over')


def update_code():
    """newest code from GitHub before each day; True when it changed (the service then restarts with it)"""
    git = ['git', '-C', ROOT]
    try:
        head = lambda: subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        branch = subprocess.run(git + ['rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True, text=True).stdout.strip() or 'main'
        old = head()
        if subprocess.run(git + ['fetch', '-q', '--depth', '1', 'origin', branch], capture_output=True, timeout=180).returncode:
            return False
        subprocess.run(git + ['reset', '-q', '--hard', 'FETCH_HEAD'], capture_output=True, timeout=60)
        new = head()
        if old and new and old != new:
            pip = os.path.join(ROOT, '.venv', 'bin', 'pip')
            if os.path.exists(pip):
                subprocess.run([pip, 'install', '-q', '-r', os.path.join(ROOT, 'collector', 'requirements.txt'),
                                '-r', os.path.join(ROOT, 'server', 'requirements.txt')], capture_output=True, timeout=600)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


async def scheduler(app):
    done_day = None
    while True:
        now = lf.now_ist()
        m = mins(now)
        if FORCE or (now.weekday() < 5 and START <= m < STOP and done_day != now.date()):
            try:
                await market_day(app)
            except Exception as ex:  # noqa: BLE001
                log('market day failed:', repr(ex)[:300])
                await asyncio.sleep(60)
                continue
            done_day = now.date()
            if FORCE:
                return
        elif m == START - 15 and now.weekday() < 5:
            if await asyncio.get_running_loop().run_in_executor(None, update_code):
                log('new code from GitHub: restarting')
                os._exit(0)
        await asyncio.sleep(30)


async def main():
    app = web.Application()
    app['hub'], app['state'] = Hub(), {}
    app['http'] = aiohttp.ClientSession()
    app.router.add_get('/ws', app['hub'].ws)
    app.router.add_get('/health', app['hub'].health)
    app.router.add_get('/', app['hub'].health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, '127.0.0.1', PORT).start()
    log('listening on 127.0.0.1:%d' % PORT)
    await scheduler(app)


if __name__ == '__main__':
    asyncio.run(main())
