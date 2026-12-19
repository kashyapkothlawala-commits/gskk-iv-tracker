"""Shared rules for the Trap & Alerts page.

Every rule is simple and written out, so a trader can read why an alert fired.
Alerts are warnings from price / IV / news data. They are not buy or sell advice.

An alert is a dict:
  k    : kind code (BULL_TRAP, GAP_UP_TRAP, ...)
  lvl  : 1 = watch, 2 = caution, 3 = high risk
  why  : [english, gujarati]  what happened
  do   : [english, gujarati]  what to watch out for
"""
import math
import re


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def alert(k, lvl, why, do):
    return {'k': k, 'lvl': lvl, 'why': why, 'do': do}


def atr(rows, n=14):
    """average true range of the n bars before the last one. rows: [date, o, h, l, c, v]"""
    if len(rows) < n + 2:
        return None
    trs = []
    for i in range(len(rows) - n - 1, len(rows) - 1):
        h, l, pc = rows[i][2], rows[i][3], rows[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return mean(trs)


def pct(a, b):
    return (a / b - 1) * 100 if a and b else None


# ---------------------------------------------------------------- daily candle traps

def candle_traps(rows):
    """Traps on the last daily candle. Needs ~25 candles."""
    if len(rows) < 25:
        return []
    out = []
    d, o, h, l, c, v = rows[-1][:6]
    pc = rows[-2][4]
    a = atr(rows)
    if not a or not pc or h <= l:
        return out
    rng = h - l
    prior = rows[-21:-1]
    hi20, lo20 = max(r[2] for r in prior), min(r[3] for r in prior)
    vols = [r[5] for r in prior if r[5]]
    avgv = mean(vols)
    volx = v / avgv if (v and avgv) else None
    pos = (c - l) / rng                       # where it closed in the day's range: 0 = low, 1 = high
    chg = pct(c, pc)
    loud = volx is not None and volx >= 1.5

    # 1) failed breakout above the 20-day high / below the 20-day low
    if h > hi20 and c < hi20 and pos < 0.4:
        out.append(alert('BULL_TRAP', 3 if loud else 2,
            ['Broke above the 20-day high %.2f, then closed back below it at %.2f%s' % (hi20, c, ' on %.1fx volume' % volx if loud else ''),
             '20 દિવસના હાઈ %.2f ઉપર ગયો, પણ પાછો નીચે %.2f પર બંધ થયો%s' % (hi20, c, ' (વોલ્યુમ %.1f ગણું)' % volx if loud else '')],
            ['Breakout buyers are trapped. Avoid fresh longs/CE buying until it closes above %.2f again.' % hi20,
             'બ્રેકઆઉટ પર ખરીદનારા ફસાયા છે. ફરી %.2f ઉપર બંધ ન થાય ત્યાં સુધી નવી ખરીદી/CE બાય ટાળો.' % hi20]))
    if l < lo20 and c > lo20 and pos > 0.6:
        out.append(alert('BEAR_TRAP', 3 if loud else 2,
            ['Broke below the 20-day low %.2f, then closed back above it at %.2f%s' % (lo20, c, ' on %.1fx volume' % volx if loud else ''),
             '20 દિવસના લો %.2f નીચે ગયો, પણ પાછો ઉપર %.2f પર બંધ થયો%s' % (lo20, c, ' (વોલ્યુમ %.1f ગણું)' % volx if loud else '')],
            ['Breakdown sellers are trapped; a short-covering bounce is possible. Avoid fresh shorts/PE buying below %.2f.' % lo20,
             'બ્રેકડાઉન પર વેચનારા ફસાયા છે, શોર્ટ કવરિંગ ઉછાળો આવી શકે. %.2f નીચે નવું શોર્ટ/PE બાય ટાળો.' % lo20]))

    # 2) gap that got filled against the gap
    gap = o - pc
    if abs(gap) >= max(0.01 * pc, 0.5 * a):
        fill = (o - c) / gap
        if fill >= 0.6:
            up = gap > 0
            out.append(alert('GAP_UP_TRAP' if up else 'GAP_DOWN_TRAP', 2,
                ['Opened %s %.1f%% but %d%% of the gap was %s by the close' % ('up' if up else 'down', abs(gap) / pc * 100, min(fill, 9.99) * 100, 'sold off' if up else 'bought back'),
                 '%.1f%% ગેપ %s ખુલ્યો પણ બંધ થતાં %d%% ગેપ %s' % (abs(gap) / pc * 100, 'અપ' if up else 'ડાઉન', min(fill, 9.99) * 100, 'વેચાઈ ગયો' if up else 'પાછો ભરાઈ ગયો')],
                ['Gap-%s buyers/sellers got trapped. Do not chase the next gap; wait for the first 30 minutes.' % ('up' if up else 'down'),
                 'ગેપ પર એન્ટ્રી કરનારા ફસાયા. આવતા ગેપમાં દોડીને એન્ટ્રી ન કરો, પહેલી 30 મિનિટ રાહ જુઓ.']))

    # 3) long wick = stop-loss hunting
    body = abs(c - o)
    up_w, lo_w = h - max(o, c), min(o, c) - l
    if rng >= 1.5 * a and body <= 0.3 * rng:
        if up_w >= 0.35 * rng and lo_w >= 0.35 * rng:
            out.append(alert('STOP_HUNT_BOTH', 2,
                ['Wide range (%.1fx normal) with long wicks on both sides' % (rng / a), 'સામાન્ય કરતાં %.1f ગણી રેન્જ, બંને બાજુ લાંબી વિક' % (rng / a)],
                ['Stop-losses on both sides were hit. Keep stops beyond %.2f / %.2f, not near the price.' % (l, h),
                 'બંને બાજુના સ્ટોપલોસ ઉડાડ્યા. સ્ટોપલોસ ભાવની નજીક નહીં, %.2f / %.2f ની બહાર રાખો.' % (l, h)]))
        elif up_w >= 0.6 * rng:
            out.append(alert('STOP_HUNT_UP', 1,
                ['Long upper wick: rallied to %.2f and was sold to %.2f' % (h, c), 'ઉપર લાંબી વિક: %.2f સુધી ગયો અને %.2f સુધી વેચાયો' % (h, c)],
                ['Sellers are active near %.2f. Short-call stops just above that get hunted.' % h, '%.2f પાસે વેચવાલી છે. તેની નજીકના સ્ટોપલોસ ઉડી શકે.' % h]))
        elif lo_w >= 0.6 * rng:
            out.append(alert('STOP_HUNT_DOWN', 1,
                ['Long lower wick: fell to %.2f and was bought to %.2f' % (l, c), 'નીચે લાંબી વિક: %.2f સુધી પડ્યો અને %.2f સુધી ખરીદાયો' % (l, c)],
                ['Buyers are active near %.2f. Short-put stops just below that get hunted.' % l, '%.2f પાસે ખરીદી છે. તેની નજીકના સ્ટોપલોસ ઉડી શકે.' % l]))

    # 4) heavy volume, no price move = positions being built quietly
    if volx is not None and volx >= 2.5 and abs(c - pc) <= 0.4 * a:
        out.append(alert('VOLUME_NO_MOVE', 2,
            ['Volume %.1fx the 20-day average but price moved only %.1f%%' % (volx, chg), 'વોલ્યુમ 20 દિવસની એવરેજ કરતાં %.1f ગણું, પણ ભાવ માત્ર %.1f%% હાલ્યો' % (volx, chg)],
            ['Big players may be building positions; a sharp move can follow. Naked option sellers be careful.',
             'મોટા ખેલાડીઓ ચુપચાપ પોઝિશન બનાવતા હોઈ શકે, પછી મોટો મૂવ આવી શકે. નેકેડ ઓપ્શન સેલર સાવધાન.']))

    # 5) unusually big day
    if abs(c - pc) >= 2.5 * a:
        down = c < pc
        out.append(alert('PANIC_DAY' if down else 'EUPHORIA_DAY', 2,
            ['Moved %+.1f%% today, %.1fx its normal daily range' % (chg, abs(c - pc) / a), 'આજે %+.1f%% મૂવ, સામાન્ય કરતાં %.1f ગણો' % (chg, abs(c - pc) / a)],
            ['After such days the next day often reverses partly. Do not chase; hedge open positions.' if not down else
             'Panic selling. Do not sell puts blindly into a falling knife, and do not buy deep OTM puts late either.',
             'આવા દિવસ પછી ઘણીવાર બીજા દિવસે થોડો રિવર્સ આવે. પાછળ દોડીને એન્ટ્રી ન કરો, ખુલ્લી પોઝિશન હેજ કરો.' if not down else
             'પેનિક સેલિંગ છે. પડતા ભાવમાં આંધળા PE વેચો નહીં, અને મોડેથી દૂરના PE પણ ન ખરીદો.']))

    # 6) volatility squeeze: smallest range of 7 days and falling ATR
    rngs = [r[2] - r[3] for r in rows[-7:]]
    a_old = atr(rows[:-10]) if len(rows) > 40 else None
    if rng == min(rngs) and a_old and a < 0.75 * a_old:
        out.append(alert('SQUEEZE', 1,
            ['Narrowest range of 7 days and daily range shrinking (%.0f%% of a few weeks ago)' % (a / a_old * 100),
             '7 દિવસની સૌથી નાની રેન્જ, અને રોજની રેન્જ ઘટી રહી છે (થોડા અઠવાડિયા પહેલાના %.0f%%)' % (a / a_old * 100)],
            ['Calm before a breakout. Option sellers: a quiet market can turn suddenly; keep hedges.',
             'બ્રેકઆઉટ પહેલાની શાંતિ. ઓપ્શન સેલર: શાંત માર્કેટ અચાનક ભાગી શકે, હેજ રાખો.']))
    return out


# ---------------------------------------------------------------- intraday (hourly spot)

def intraday_traps(points, a):
    """points: [(slot, price)] of today in time order, a = daily ATR"""
    if len(points) < 3 or not a:
        return []
    first, last = points[0][1], points[-1][1]
    hi, lo = max(p for _, p in points), min(p for _, p in points)
    out = []
    if hi - first >= 0.6 * a and hi - last >= 0.7 * (hi - first):
        out.append(alert('INTRADAY_BULL_TRAP', 2,
            ['Rallied from %.2f to %.2f after 9:30, now back at %.2f' % (first, hi, last), '9:30 પછી %.2f થી %.2f સુધી ગયો, હવે પાછો %.2f' % (first, hi, last)],
            ['Today\'s breakout buyers are trapped. Avoid buying calls on the next spike.', 'આજે ઉપર ખરીદનારા ફસાયા. ફરી ઉછાળે CE ખરીદવાનું ટાળો.']))
    if first - lo >= 0.6 * a and last - lo >= 0.7 * (first - lo):
        out.append(alert('INTRADAY_BEAR_TRAP', 2,
            ['Fell from %.2f to %.2f after 9:30, now back at %.2f' % (first, lo, last), '9:30 પછી %.2f થી %.2f સુધી પડ્યો, હવે પાછો %.2f' % (first, lo, last)],
            ['Today\'s breakdown sellers are trapped. Avoid buying puts on the next dip.', 'આજે નીચે વેચનારા ફસાયા. ફરી ઘટાડે PE ખરીદવાનું ટાળો.']))
    return out


# ---------------------------------------------------------------- IV traps

def iv_traps(iv_now, iv_prev, iv_930, ivp, price_chg, atr_pct, res_days, res_before_exp, dte):
    """iv_now: latest ATM IV, iv_prev: previous day's close IV, iv_930: today's 9:30 IV,
    ivp: 1-year IV percentile, price_chg: % change vs previous close, atr_pct: ATR as % of price,
    res_days: calendar days to the next result (None = none known), dte: days to expiry"""
    out = []
    flat = price_chg is not None and atr_pct and abs(price_chg) < 0.5 * atr_pct
    if iv_now and iv_prev and flat:
        d = iv_now - iv_prev
        if d >= max(2.0, 0.08 * iv_prev):
            known = res_days is not None and 0 <= res_days <= 10
            out.append(alert('IV_UP_PRICE_FLAT', 2 if known else 3,
                ['IV jumped %.1f → %.1f while the price moved only %+.1f%%' % (iv_prev, iv_now, price_chg),
                 'ભાવ માત્ર %+.1f%% હાલ્યો પણ IV %.1f થી %.1f થઈ' % (price_chg, iv_prev, iv_now)],
                ['Option buyers are paying up for protection. ' + ('The result is close.' if known else 'No result is due, so news or an event may be expected.') + ' Sellers: keep hedges.',
                 'ઓપ્શનમાં પ્રોટેક્શનની ખરીદી વધી છે. ' + ('રિઝલ્ટ નજીક છે.' if known else 'રિઝલ્ટ નથી, એટલે કોઈ ન્યૂઝ/ઇવેન્ટની ધારણા હોઈ શકે.') + ' સેલર હેજ રાખે.']))
    if iv_now and iv_930 and iv_now - iv_930 >= max(2.0, 0.10 * iv_930):
        out.append(alert('IV_SPIKE_TODAY', 2,
            ['IV up from %.1f at 9:30 to %.1f now' % (iv_930, iv_now), 'IV 9:30 એ %.1f હતી, હવે %.1f' % (iv_930, iv_now)],
            ['Fear is rising inside the day. Avoid adding short options until it cools.', 'દિવસ દરમિયાન ડર વધી રહ્યો છે. ઠંડું ન પડે ત્યાં સુધી નવા ઓપ્શન ન વેચો.']))
    if ivp is not None and ivp >= 90 and not (res_days is not None and 0 <= res_days <= 10):
        out.append(alert('IV_EXPENSIVE_BUYER_TRAP', 1,
            ['IV is higher than %d%% of the last year with no result near' % ivp, 'IV છેલ્લા 1 વર્ષના %d%% કરતાં વધારે, અને રિઝલ્ટ નજીક નથી' % ivp],
            ['Options are expensive. Buyers can lose even if direction is right when IV cools.', 'ઓપ્શન મોંઘા છે. IV ઘટે તો સાચી દિશા છતાં બાયરને નુકસાન થઈ શકે.']))
    if ivp is not None and ivp <= 10 and res_before_exp:
        out.append(alert('IV_CHEAP_BEFORE_RESULT', 2,
            ['IV is near its 1-year low (%d%%) although a result comes before expiry' % ivp, 'એક્સપાયરી પહેલા રિઝલ્ટ છે છતાં IV 1 વર્ષના નીચલા સ્તરે (%d%%)' % ivp],
            ['Selling cheap options before a result is a common trap: the result gap can exceed the premium.', 'રિઝલ્ટ પહેલા સસ્તા ઓપ્શન વેચવા એ મોટો ટ્રેપ છે: રિઝલ્ટનો ગેપ પ્રીમિયમ કરતાં મોટો હોઈ શકે.']))
    if res_days is not None and 0 <= res_days <= 3:
        out.append(alert('RESULT_NEAR', 2,
            ['Result in %d day(s)' % res_days if res_days else 'Result today', 'રિઝલ્ટ %d દિવસમાં' % res_days if res_days else 'આજે રિઝલ્ટ'],
            ['Buyers face an IV crush after the result; sellers face a gap. A narrow hedge does not cover a big gap.',
             'રિઝલ્ટ પછી બાયરને IV ક્રશ, સેલરને ગેપ રિસ્ક. સાંકડો હેજ મોટા ગેપને કવર નથી કરતો.']))
    return out


# ---------------------------------------------------------------- news

# (code, weight, [en label, gu label], regex on lower-case headline)
NEWS_RULES = [
    ('WAR', 3, ['War / conflict', 'યુદ્ધ / તણાવ'],
     r'\b(war|wars|missile|missiles|airstrike|air strike|invasion|invade[sd]?|troops|military strike|drone attack|terror|terrorist|bomb(ing)?|nuclear|ceasefire|border clash|escalat\w*|retaliat\w*|hostilit\w*)\b'),
    ('CRASH', 3, ['Crash / panic', 'ક્રેશ / પેનિક'],
     r'\b(crash\w*|plunge[sd]?|plunging|tumble[sd]?|tank(s|ed)?|sell-?off|rout|bloodbath|panic|meltdown|freefall|black (monday|friday)|lower circuit|wipe[sd]? out|biggest (fall|drop|loss)|slump\w*|crater\w*)\b'),
    ('TRADE', 2, ['Tariff / sanctions', 'ટેરિફ / પ્રતિબંધ'],
     r'\b(tariffs?|sanctions?|trade war|export ban|import ban|embargo|duty hike|anti-dumping)\b'),
    ('RATES', 2, ['Fed / RBI / inflation', 'ફેડ / RBI / મોંઘવારી'],
     r'\b(fed|fomc|federal reserve|powell|rbi|repo rate|rate (hike|cut)|monetary policy|mpc|inflation|cpi|bond yields?|treasury yields?|recession|gdp)\b'),
    ('COMPANY_RISK', 3, ['Company risk', 'કંપની રિસ્ક'],
     r'\b(fraud|raid(s|ed)?|probe|investigation|sebi (order|bans?|notice)|show[- ]cause|default(s|ed)?|downgrade[sd]?|resign\w*|auditor|pledge[sd]?|insolvency|bankrupt\w*|penalt(y|ies)|fined|fire at|blast|shutdown|recall|block deal|stake sale|ofs|promoters? sell\w*|whistleblower|forensic|accounting lapse|income tax (raid|search)|ed (raid|search)|cbi)\b'),
    ('FNO_RULES', 2, ['F&O / SEBI rules', 'F&O / SEBI નિયમ'],
     r'\b(stt|f&o ban|ban period|mwpl|lot size|margin rules?|weekly expir\w*|sebi (rules?|norms?|circular|curbs?)|derivatives? (rules?|curbs?|norms?)|peak margin)\b'),
    ('OIL_FX', 2, ['Crude / rupee', 'ક્રૂડ / રૂપિયો'],
     r'\b(crude|brent|oil prices?|opec|rupee (falls?|hits?|slumps?|record low|weakens?)|record low against|dollar index|fii (selling|outflows?)|fpi (selling|outflows?)|foreign investors? (sell|pull))\b'),
    ('BIG_UP', 1, ['Big positive', 'મોટા પોઝિટિવ સમાચાર'],
     r'\b(surge[sd]?|soar\w*|skyrocket\w*|record high|all-time high|rall(y|ies|ied)|jump(s|ed)?|order win|bags? order|buyback|bonus issue|upgrade[sd]?|acquisition|merger|demerger)\b'),
    ('ELECTION', 2, ['Election / politics', 'ચૂંટણી / રાજકારણ'],
     r'\b(election results?|exit polls?|no-confidence|government falls|coalition crisis|budget 20\d\d|union budget)\b'),
]
NEWS_RX = [(c, w, lab, re.compile(rx)) for c, w, lab, rx in NEWS_RULES]


def classify(title):
    t = title.lower()
    tags, score = [], 0
    for code, w, _, rx in NEWS_RX:
        if rx.search(t):
            tags.append(code)
            score += w
    return tags, score


def name_aliases(symbol, company, extra=()):
    """words to look for in headlines for one F&O script"""
    al = set(a.strip().lower() for a in extra if a.strip())
    if company:
        n = re.sub(r'\b(limited|ltd\.?|corporation|corp\.?|company|co\.?|industries|india|of|the|\(india\))\b', ' ', company.lower())
        n = re.sub(r'[^a-z0-9& ]', ' ', n)
        n = ' '.join(n.split())
        full = ' '.join(re.sub(r'\b(limited|ltd\.?)\b', ' ', company.lower()).split())
        if len(full) >= 6:
            al.add(full)
        if len(n) >= 6 and len(n.split()) >= 2:
            al.add(n)
    if len(symbol) >= 3 and symbol.isalpha():
        al.add(symbol.lower())
    return sorted(al)


COMMON_WORDS = {'idea', 'trent', 'titan', 'star', 'max', 'rain', 'atul', 'tata', 'adani', 'bajaj', 'bank',
                'power', 'steel', 'oil', 'gas', 'india', 'indian', 'national', 'state', 'united', 'one', 'life', 'eternal', 'hal', 'lic', 'reliance', 'vedanta'}


def match_symbols(title, alias_map):
    """alias_map: symbol -> [aliases]. Exact word match. Plain-English words need the upper-case ticker."""
    t = ' ' + re.sub(r'[^a-z0-9& ]', ' ', title.lower()) + ' '
    hits = []
    for sym, als in alias_map.items():
        for a in als:
            if a in COMMON_WORDS:
                # plain word: needs the ticker / name in capitals, or "<name> shares/stock/ltd/q2"
                if (re.search(r'\b(%s|%s)\b' % (re.escape(sym), re.escape(a.upper())), title) or
                        re.search(r' %s (shares?|stock|ltd|limited|q[1-4]) ' % re.escape(a), t)):
                    hits.append(sym)
                    break
                continue
            if ' %s ' % a in t:
                hits.append(sym)
                break
    return hits


# ---------------------------------------------------------------- market risk meter

def risk_meter(parts):
    """parts: list of (points, [en, gu]) -> {'score', 'level', 'label', 'why'}"""
    score = max(0, min(100, sum(p for p, _ in parts)))
    if score >= 60:
        lvl, lab = 3, ['High risk: panic possible', 'હાઈ રિસ્ક: પેનિક આવી શકે']
    elif score >= 35:
        lvl, lab = 2, ['Caution', 'સાવધાન']
    elif score >= 15:
        lvl, lab = 1, ['Watch', 'ધ્યાન રાખો']
    else:
        lvl, lab = 0, ['Calm', 'શાંત']
    return {'score': round(score), 'lvl': lvl, 'label': lab,
            'why': [w for p, w in sorted(parts, key=lambda x: -x[0]) if p > 0]}
