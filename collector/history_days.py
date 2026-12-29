"""One line per F&O stock and trading day since 2008, worked out from NSE's public daily files (used by build_history.py).

For every stock that had a futures contract that day: the share's open / high / low / close, and for the current and the
next monthly expiry the ATM strike, the closing call and put price of that strike and the IV of the two together.
 - ATM = the strike nearest to the share's close where the call AND the put traded that day (strike within 6 % of the close)
 - IV = the volatility at which Black-76 gives exactly this call + put, with that month's future as the price
 - no trade in one of the two, or prices that do not fit each other (call - put far from future - strike) = the next
   nearest strike
 - no strike with both: when the call or the put near the price traded, and the future too, the other one is worked out
   from the future (call - put = future - strike) and the line is marked x = 1. Common before 2013, when few stock options
   traded. Checked on days that have both: the IV from one side is within 4 % on half the days, within 15 % on most
 - otherwise the IV and the jodi stay empty
"""
import csv
import datetime as dt
import io
import math
import time
import urllib.error
import urllib.request
import zipfile

URL = 'https://nsearchives.nseindia.com/content/'
NEW = dt.date(2024, 7, 1)             # NSE changed the file format
RATE = 0.07
FAR = 0.06                            # the ATM strike may be this far from the price
ONE = 0.05                            # the same limit when only the call or only the put traded
MISFIT = 0.35                         # call - put may differ from future - strike by this part of the jodi
COLS = ['d', 's', 'isin', 'o', 'h', 'l', 'c', 'pc', 'e1', 'k1', 'ce1', 'pe1', 'iv1', 'x1', 'e2', 'k2', 'ce2', 'pe2', 'iv2', 'x2']


# ---------------------------------------------------------------- download

def url(kind, d):
    mon = d.strftime('%b').upper()
    if d >= NEW:
        return URL + '%s/BhavCopy_NSE_%s_0_0_0_%s_F_0000.csv.zip' % (kind, kind.upper(), d.strftime('%Y%m%d'))
    folder = {'fo': 'DERIVATIVES', 'cm': 'EQUITIES'}[kind]
    return URL + 'historical/%s/%d/%s/%s%02d%s%dbhav.csv.zip' % (folder, d.year, mon, kind, d.day, mon, d.year)


def fetch(kind, d, tries=5):
    """the zip file of one day, None when NSE has none (holiday)"""
    for i in range(tries):
        try:
            req = urllib.request.Request(url(kind, d), headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
            if b[:2] == b'PK' and zipfile.ZipFile(io.BytesIO(b)).testzip() is None:
                return b
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except (OSError, zipfile.BadZipFile):
            pass
        time.sleep(2 + 3 * i)
    raise RuntimeError('NSE did not answer: %s %s' % (kind, d))


# ---------------------------------------------------------------- option maths

def cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def straddle(f, k, t, v):
    """call + put (Black-76)"""
    s = v * math.sqrt(t)
    d1 = math.log(f / k) / s + s / 2
    return math.exp(-RATE * t) * (f * (2 * cdf(d1) - 1) - k * (2 * cdf(d1 - s) - 1))


def straddle_iv(price, f, k, t):
    """IV in %, None when no volatility between 5 % and 400 % gives this price"""
    lo, hi = 0.05, 4.0
    if t <= 0 or not straddle(f, k, t, lo) < price < straddle(f, k, t, hi):
        return None
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if straddle(f, k, t, m) < price else (lo, m)
    return round(50 * (lo + hi), 2)


def atm(day, exp, opt, fut, spot):
    """(strike, call, put, iv, 1 when one side is worked out) of the best strike near the price, or empty values"""
    t = (exp - day).days / 365
    f = fut or spot * math.exp(RATE * t)
    if abs(f / spot - 1) > 0.12:                  # an old price of a future that hardly trades
        f = spot * math.exp(RATE * t)
    for k in sorted((k for k in opt if len(opt[k]) == 2 and abs(k / spot - 1) <= FAR), key=lambda k: abs(k - spot))[:4]:
        c, p = opt[k]['C'], opt[k]['P']
        if abs(c - p - (f - k) * math.exp(-RATE * t)) > MISFIT * (c + p):
            continue
        iv = straddle_iv(c + p, f, k, t) if t > 0 else None
        if iv or t == 0:
            return k, c, p, iv, None
    if t > 0 and fut and f == fut:
        for k in sorted((k for k in opt if abs(k / spot - 1) <= ONE), key=lambda k: abs(k - spot))[:4]:
            gap = (f - k) * math.exp(-RATE * t)
            for side in sorted(opt[k]):
                c = opt[k]['C'] if side == 'C' else opt[k]['P'] + gap
                p = opt[k]['P'] if side == 'P' else opt[k]['C'] - gap
                iv = straddle_iv(c + p, f, k, t) if min(c, p) > 0.1 * max(c, p) else None
                if iv:
                    return k, c, p, iv, 1
    return None, None, None, None, None


# ---------------------------------------------------------------- one day

def table(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    rd = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), 'utf-8', errors='replace'))
    head = {n.strip(): i for i, n in enumerate(next(rd))}
    return head, rd


def num(v):
    try:
        return float(v)
    except ValueError:
        return 0.0


def exp_day(v, cache={}):
    v = v.strip()
    if v not in cache:
        cache[v] = dt.date.fromisoformat(v[:10]) if v[:4].isdigit() else dt.datetime.strptime(v.title(), '%d-%b-%y' if len(v) == 9 else '%d-%b-%Y').date()
    return cache[v]


def shares(day, blob):
    """{symbol: (isin, open, high, low, close, previous close)}"""
    h, rd = table(blob)
    new = 'TckrSymb' in h
    n = [h.get(x) for x in (['TckrSymb', 'SctySrs', 'ISIN', 'OpnPric', 'HghPric', 'LwPric', 'ClsPric', 'PrvsClsgPric'] if new else
                            ['SYMBOL', 'SERIES', 'ISIN', 'OPEN', 'HIGH', 'LOW', 'CLOSE', 'PREVCLOSE'])]
    out = {}
    for r in rd:
        if len(r) < 8 or r[n[1]].strip() not in ('EQ', 'BE', 'BZ'):
            continue
        s = r[n[0]].strip()
        if s in out and r[n[1]].strip() != 'EQ':
            continue
        out[s] = (r[n[2]].strip() if n[2] is not None else '',) + tuple(num(r[i]) for i in n[3:])
    return out


def rows(day, cm, fo):
    """the lines (COLS) of one day from its two zip files"""
    px = shares(day, cm)
    h, rd = table(fo)
    new = 'TckrSymb' in h
    if 'OPTIONTYPE' in h:                         # the file of 5 Feb 2008
        h['OPTION_TYP'] = h['OPTIONTYPE']
    n = [h[x] for x in (['FinInstrmTp', 'TckrSymb', 'XpryDt', 'StrkPric', 'OptnTp', 'ClsPric', 'TtlTradgVol'] if new else
                        ['INSTRUMENT', 'SYMBOL', 'EXPIRY_DT', 'STRIKE_PR', 'OPTION_TYP', 'CLOSE', 'CONTRACTS'])]
    ty, sy, ex, st, op, cl, vo = n
    fut, opt = {}, {}
    fkind, okind = ('STF', 'STO') if new else ('FUTSTK', 'OPTSTK')
    for r in rd:
        if len(r) <= vo:
            continue
        kind = r[ty]
        if kind == fkind:
            fut.setdefault(r[sy].strip(), {})[exp_day(r[ex])] = num(r[cl]) if num(r[vo]) > 0 else 0
        elif kind == okind and num(r[vo]) > 0 and num(r[cl]) > 0:
            opt.setdefault((r[sy].strip(), exp_day(r[ex])), {}).setdefault(num(r[st]), {})[r[op][0]] = num(r[cl])
    out = []
    for s, months in sorted(fut.items()):
        if s not in px or not px[s][4]:
            continue
        line = [day.isoformat(), s] + list(px[s])
        exps = [e for e in sorted(months) if e >= day][:2]
        for e in exps + [None] * (2 - len(exps)):
            line += [e.isoformat()] + list(atm(day, e, opt.get((s, e), {}), months[e], px[s][4])) if e else [None] * 6
        out.append(line)
    return out
