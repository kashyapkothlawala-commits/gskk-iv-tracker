"""Fetch ATM IV of every NSE F&O script from Angel One SmartAPI and save it.

Runs once per slot (9:30, 10:30, 11:30, 12:00, 12:30 ... 14:30, 15:25 IST) from GitHub Actions.
Credentials come only from environment variables (GitHub Secrets):
  ANGEL_API_KEY, ANGEL_CLIENT_CODE, ANGEL_PIN, ANGEL_TOTP_SECRET

ATM IV = average of CE and PE implied volatility at the strike nearest to the
spot price. Current-month expiry; in the last 5 days before expiry the
next month is saved too, and on expiry day only the next month is used.
"""
import datetime as dt
import json
import os
import sys
import time
from collections import defaultdict

import re

import pyotp
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYM_DIR = os.path.join(ROOT, 'docs', 'data', 'sym')
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BASE = 'https://apiconnect.angelone.in'
SCRIP_MASTER = 'https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json'
DRY_RUN = bool(os.environ.get('DRY_RUN'))  # test: print only, save nothing
NEXT_DAYS = int(os.environ.get('NEXT_DAYS', '5'))
SLOTS = ['09:30', '10:30', '11:30', '12:00', '12:30', '13:30', '14:30', '15:25']
INDEX_TOKENS = {'NIFTY': '99926000', 'BANKNIFTY': '99926009'}
VIX_TOKEN = '99926017'
GREEK_GAP = float(os.environ.get('GREEK_GAP_SEC', '1.1'))  # stay under the API rate limit


def safe(sym):
    return re.sub(r'[^A-Z0-9_-]', '_', sym)


class Angel:
    def __init__(self):
        self.s = requests.Session()
        self.key = os.environ['ANGEL_API_KEY']
        self.headers = {
            'Content-Type': 'application/json', 'Accept': 'application/json',
            'X-UserType': 'USER', 'X-SourceID': 'WEB', 'X-ClientLocalIP': '127.0.0.1',
            'X-ClientPublicIP': '127.0.0.1', 'X-MACAddress': '00:00:00:00:00:00',
            'X-PrivateKey': self.key,
        }

    def login(self):
        body = {'clientcode': os.environ['ANGEL_CLIENT_CODE'], 'password': os.environ['ANGEL_PIN'],
                'totp': pyotp.TOTP(os.environ['ANGEL_TOTP_SECRET']).now()}
        r = self.post('/rest/auth/angelbroking/user/v1/loginByPassword', body, auth=False)
        self.headers['Authorization'] = 'Bearer ' + r['data']['jwtToken']

    def post(self, path, body, auth=True, tries=4):
        for i in range(tries):
            resp = self.s.post(BASE + path, json=body, headers=self.headers, timeout=30)
            try:
                data = resp.json()
            except ValueError:
                data = {'status': False, 'message': resp.text[:200]}
            if data.get('status'):
                return data
            if resp.status_code == 403 or 'rate' in str(data.get('message', '')).lower() or 'access denied' in str(data).lower():
                time.sleep(2 * (i + 1))
                continue
            return data
        return data

    def ltp(self, exchange_tokens):
        """exchange_tokens: {'NSE': [...]} -> {token: ltp}"""
        out = {}
        flat = [(ex, t) for ex, ts in exchange_tokens.items() for t in ts]
        for i in range(0, len(flat), 50):
            chunk = defaultdict(list)
            for ex, t in flat[i:i + 50]:
                chunk[ex].append(t)
            r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'LTP', 'exchangeTokens': chunk})
            for row in (r.get('data') or {}).get('fetched', []):
                out[str(row['symbolToken'])] = float(row['ltp'])
            time.sleep(1.1)
        return out

    def full(self, exchange_tokens, gap=1.1):
        """FULL quotes (ltp, close, OI, volume ...) in batches of 50 -> {token: row}"""
        out = {}
        flat = [(ex, t) for ex, ts in exchange_tokens.items() for t in ts]
        for i in range(0, len(flat), 50):
            chunk = defaultdict(list)
            for ex, t in flat[i:i + 50]:
                chunk[ex].append(t)
            r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'FULL', 'exchangeTokens': chunk})
            for row in (r.get('data') or {}).get('fetched', []):
                out[str(row['symbolToken'])] = row
            time.sleep(gap)
        return out

    def full_quote(self, exchange, token):
        r = self.post('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'FULL', 'exchangeTokens': {exchange: [token]}})
        rows = (r.get('data') or {}).get('fetched') or []
        return rows[0] if rows else None

    def greeks(self, name, expiry):
        r = self.post('/rest/secure/angelbroking/marketData/v1/optionGreek', {'name': name, 'expirydate': expiry})
        return r.get('data') or []


def load_master():
    rows = requests.get(SCRIP_MASTER, timeout=120).json()
    today = dt.datetime.now(IST).date()
    expiries = defaultdict(set)   # name -> monthly option expiries
    opts = defaultdict(set)
    spot = {}                     # name -> NSE cash token
    eq = {}
    opt_tok = {}                  # (name, expiry, strike, 'CE'/'PE') -> NFO token
    lots = {}                     # name -> lot size (for the strategy builder)
    fut_tok = {}                  # (name, expiry) -> NFO futures token (for OI buildup)
    for r in rows:
        seg, typ = r.get('exch_seg'), r.get('instrumenttype')
        if seg == 'NFO' and typ in ('OPTSTK', 'OPTIDX'):
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            if e >= today:
                opts[r['name']].add(e)
                try:
                    lots.setdefault(r['name'], int(float(r.get('lotsize') or 0)))
                except ValueError:
                    pass
                try:
                    k = round(float(r['strike']) / 100, 2)
                    opt_tok[(r['name'], e, k, r['symbol'][-2:])] = r['token']
                except (KeyError, ValueError):
                    pass
        elif seg == 'NFO' and typ in ('FUTSTK', 'FUTIDX'):
            e = dt.datetime.strptime(r['expiry'], '%d%b%Y').date()
            if e >= today:
                expiries[r['name']].add(e)   # futures expiries == monthly expiries
                fut_tok[(r['name'], e)] = r['token']
        elif seg == 'NSE' and r.get('symbol', '').endswith('-EQ'):
            eq[r['name']] = r['token']
    names = sorted(n for n in opts if n in expiries)
    for n in names:
        spot[n] = INDEX_TOKENS.get(n) or eq.get(n)
    return names, expiries, spot, opt_tok, lots, fut_tok


def parse_feed_day(v):
    for fmt in ('%d-%b-%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return dt.datetime.strptime(str(v)[:20].strip(), fmt).date()
        except ValueError:
            pass
    return None


def weekdays_between(a, b):
    """trading-ish days after a up to and including b (weekends skipped)."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def pick_expiries(monthly, today):
    """Rule (as in the Excel):
    - normally: current month only
    - last NEXT_DAYS days before expiry: current month (main) + next month (extra)
    - on expiry day: next month only
    returns (main_expiry, extra_next_expiry_or_None)"""
    ms = sorted(e for e in monthly if e >= today)
    if not ms:
        return None, None
    cur = ms[0]
    nxt = ms[1] if len(ms) > 1 else None
    if cur == today:
        return nxt, None
    if nxt and weekdays_between(today, cur) <= NEXT_DAYS:
        return cur, nxt
    return cur, None


def atm_iv(chain, spot_price):
    by_strike = defaultdict(dict)
    for g in chain:
        try:
            iv = float(g['impliedVolatility'])
            k = float(g['strikePrice'])
        except (KeyError, TypeError, ValueError):
            continue
        if iv > 0:
            by_strike[k][g.get('optionType', '')[:2].upper()] = iv
    if not by_strike:
        return None, None
    if spot_price is None:  # fall back: strike whose CE delta is closest to 0.5
        best = min(chain, key=lambda g: abs(abs(float(g.get('delta') or 0)) - 0.5))
        strike = float(best['strikePrice'])
    else:
        strike = min(by_strike, key=lambda k: abs(k - spot_price))
    ivs = list(by_strike[strike].values())
    v = sum(ivs) / len(ivs)
    if v < 3:   # API gave a fraction, convert to percent
        v *= 100
    return round(v, 2), strike


def current_slot(now):
    hm = now.strftime('%H:%M')
    forced = os.environ.get('SLOT')
    if forced:
        return forced
    # the slot whose time is closest to now (runs start a few minutes early and wait)
    def mins(s):
        h, m = map(int, s.split(':'))
        return h * 60 + m
    n = mins(hm)
    return min(SLOTS, key=lambda s: abs(mins(s) - n))


def wait_until(slot):
    now = dt.datetime.now(IST)
    h, m = map(int, slot.split(':'))
    target = now.replace(hour=h, minute=m, second=0, microsecond=0)
    secs = (target - now).total_seconds()
    if 0 < secs < 40 * 60:
        print('waiting %.0f s for %s' % (secs, slot))
        time.sleep(secs)


def save(sym, ts, iv, key='iv'):
    if DRY_RUN:
        print('DRY', sym, key, ts, iv)
        return
    """key 'iv' = main series, 'nx' = next-month series (expiry week only)"""
    path = os.path.join(SYM_DIR, safe(sym) + '.json')
    data = {'symbol': sym, 'iv': []}
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
    series = data.get(key, [])
    data[key] = sorted([p for p in series if p[0] != ts] + [[ts, iv]])
    with open(path, 'w') as f:
        json.dump(data, f, separators=(',', ':'))


def save_contracts(atm, opt_tok, lots, quotes, spot_tok, ts):
    """docs/data/contracts.json: lot size, strike gap, expiry and spot of every script
    (used by the strategy builder page)"""
    strikes = defaultdict(set)
    for (n, e, k, _t) in opt_tok:
        if n in atm and e == atm[n][0]:
            strikes[n].add(k)
    out = {}
    for n, (e, k) in atm.items():
        ks = sorted(strikes[n])
        near = sorted(ks, key=lambda x: abs(x - k))[:6]
        gaps = sorted({round(abs(a - b), 2) for a in near for b in near if a != b})
        out[n] = {'lot': lots.get(n) or None, 'gap': gaps[0] if gaps else None, 'exp': e.isoformat(),
                  'atm': k, 'px': quotes.get(spot_tok.get(n) or '')}
    if DRY_RUN:
        print('DRY contracts', len(out)); return
    with open(os.path.join(ROOT, 'docs', 'data', 'contracts.json'), 'w') as f:
        json.dump({'t': ts, 'c': out}, f, separators=(',', ':'))


def main():
    now = dt.datetime.now(IST)
    if now.weekday() >= 5 and not os.environ.get('FORCE'):
        print('weekend, nothing to do'); return
    slot = current_slot(now)
    if not DRY_RUN:
        wait_until(slot)
    today = dt.datetime.now(IST).date()
    ts = '%s %s' % (today.isoformat(), slot)

    api = Angel()
    api.login()
    names, monthly, spot_tok, opt_tok, lots, fut_tok = load_master()
    print('F&O names:', len(names))

    quotes = api.ltp({'NSE': [t for t in spot_tok.values() if t]})
    vix = api.full_quote('NSE', VIX_TOKEN)
    if vix is None:
        print('could not read India VIX quote'); sys.exit(1)
    feed_day = parse_feed_day(vix.get('exchFeedTime'))
    if feed_day and feed_day != today and not os.environ.get('FORCE'):
        print('market closed today (last feed %s), skipping' % vix.get('exchFeedTime')); return
    save('INDIAVIX', ts, round(float(vix['ltp']), 2))

    ok = 0
    atm = {}   # name -> (expiry, strike) of the main series
    chains = {}  # name -> option greeks of the main expiry (IV / delta per strike, for the option chain page)
    for n in names:
        exp, nxt = pick_expiries(monthly[n], today)
        if not exp:
            continue
        sp = quotes.get(spot_tok.get(n) or '')
        for key, e in (('iv', exp), ('nx', nxt)):
            if not e:
                continue
            chain = api.greeks(n, e.strftime('%d%b%Y').upper())
            time.sleep(GREEK_GAP)
            iv, strike = atm_iv(chain, sp)
            if iv:
                save(n, ts, iv, key)
                ok += key == 'iv'
                if key == 'iv':
                    atm[n] = (e, strike)
                    chains[n] = chain
            else:
                print('no IV for', n, e)
    # spot price and ATM straddle premium (CE + PE) of the main expiry
    want = {}
    for n, (e, k) in atm.items():
        ce, pe = opt_tok.get((n, e, round(k, 2), 'CE')), opt_tok.get((n, e, round(k, 2), 'PE'))
        if ce and pe:
            want[n] = (ce, pe)
    prem = api.ltp({'NFO': [t for pair in want.values() for t in pair]})
    for n in atm:
        sp = quotes.get(spot_tok.get(n) or '')
        if sp:
            save(n, ts, round(sp, 2), 'px')
        if n in want and want[n][0] in prem and want[n][1] in prem:
            save(n, ts, round(prem[want[n][0]] + prem[want[n][1]], 2), 'st')
    save_contracts(atm, opt_tok, lots, quotes, spot_tok, ts)
    if not DRY_RUN or os.environ.get('OI_DRY'):
        try:   # option chain OI + futures OI buildup; a failure here never stops the IV run
            import oi_snapshot
            oi_snapshot.collect(api, ts, atm, opt_tok, fut_tok, chains, quotes, spot_tok, dry=DRY_RUN)
        except Exception as ex:  # noqa: BLE001
            print('OI snapshot failed:', repr(ex))
    print('saved %d scripts for %s, straddles %d' % (ok, ts, len(want)))
    if ok == 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
