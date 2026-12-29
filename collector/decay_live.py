"""Today's prices of the four strikes of every hedged trade on the Next Month Decay page.

fetch_iv.py calls collect() once per slot, after the main IV is on the website. It uses that run's own
Angel login and token list. It must never slow or stop the IV run, so it makes at most MAX_CALLS quote
calls, tries each one once, and is left behind after LIMIT seconds. When Angel refuses, the page keeps
the prices of the slot before (with their time) or the closing prices.

Saved in next_decay.json (private bucket 'owner'):
  lv = {t: 'YYYY-MM-DD HH:MM', q: {script: [[price, kind] or null, ...]}}   same order as the row's legs
  kind 1 = the price a trade gets now (buyer's price for a sold strike, seller's price for a bought one),
  kind 0 = last traded price of today (no buyer or seller, or the market is closed)
The repository and its logs are public: print counts only."""
import datetime as dt
import json
import os
import threading
import time

import requests

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
FILE = 'next_decay.json'
QUOTE = 'https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/'
LIMIT = float(os.environ.get('DECAY_LIVE_SEC', '25'))   # the IV run never waits longer than this
MAX_CALLS = 3      # 50 contracts per call, 4 per stock


def tokens(d, opt_tok):
    """{script: [token or None] * 4} for the ready and the check-price stocks, ready first"""
    end = dt.date.fromisoformat(d['end'])
    rows = sorted((r for r in d['rows'] if r['g'] in 'AB' and r.get('legs')), key=lambda r: r['g'])
    return {r['s']: [opt_tok.get((r['s'], end, round(float(k), 2), cp + 'E')) for _, cp, k, _ in r['legs']]
            for r in rows[:MAX_CALLS * 50 // 4]}


def best(q, side):
    try:
        return float(q['depth'][side][0]['price'] or 0)
    except (KeyError, IndexError, TypeError, ValueError):
        return 0


def price(q, qty, now):
    """[price, kind] of one strike, None when it has no price of today"""
    if not q:
        return None
    if now.time() < dt.time(15, 30):
        p = best(q, 'buy' if qty < 0 else 'sell')
        if p > 0:
            return [p, 1]
    try:
        day = dt.datetime.strptime(str(q['exchTradeTime'])[:11], '%d-%b-%Y').date()
        p = float(q['ltp'])
    except (KeyError, TypeError, ValueError):
        return None
    return [p, 0] if p > 0 and day == now.date() else None


def quotes(api, toks):
    """FULL quotes, one try per call; stops at the first refusal"""
    out = {}
    for i in range(0, len(toks), 50):
        api.pace('quote', 0.4)
        r = requests.post(QUOTE, json={'mode': 'FULL', 'exchangeTokens': {'NFO': toks[i:i + 50]}},
                          headers=api.headers, timeout=8)
        rows = (r.json().get('data') or {}).get('fetched') if r.ok else None
        if not rows:
            print('decay live: Angel gave no prices (HTTP %d)' % r.status_code)
            break
        out.update({str(x['symbolToken']): x for x in rows})
    return out


def update(api, opt_tok, box, stop, dry=False, clock=lambda: dt.datetime.now(IST)):
    d = json.loads(box.download(FILE))
    want = tokens(d, opt_tok)
    toks = sorted({t for ts in want.values() for t in ts if t})
    if not toks or stop.is_set():
        return
    got, now = quotes(api, toks), clock()
    side = {r['s']: [leg[0] for leg in r['legs']] for r in d['rows'] if r['s'] in want}
    q = {s: [price(got.get(t), n, now) for t, n in zip(ts, side[s])] for s, ts in want.items()}
    q = {s: v for s, v in q.items() if any(v)}
    print('decay live: %d of %d stocks have prices, all four strikes: %d' % (len(q), len(want), sum(all(v) for v in q.values())))
    if not q or dry or stop.is_set():
        return
    d['lv'] = {'t': now.strftime('%Y-%m-%d %H:%M'), 'q': q}
    box.upload(FILE, json.dumps(d, separators=(',', ':')).encode(),
               {'content-type': 'application/json', 'upsert': 'true', 'cache-control': '0'})


def collect(api, opt_tok, dry=False, limit=LIMIT):
    """never raises and never takes longer than `limit` seconds"""
    stop, t0 = threading.Event(), time.monotonic()

    def work():
        try:
            import paper_calls
            box = paper_calls.storage()
            if box:
                update(api, opt_tok, box, stop, dry)
        except Exception as ex:  # noqa: BLE001
            print('decay live failed:', type(ex).__name__)
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(limit)
    stop.set()
    print('decay live: %s after %.0f s' % ('left behind' if th.is_alive() else 'finished', time.monotonic() - t0))
