"""Company Desk message on Telegram, so that nobody has to open a page: what to buy or sell, how many lots, the most it
can lose and what to close. Sent by the IV run:
  every trading day after the 14:30 run     the one message of the day, also when there is nothing to do
  after any other run                       only when a call hit its target or stop loss (not while its side is still on paper)
  Friday after the 15:25 run                the record of the week
Reads strategy_calls.json and plan.json from the private bucket and the capital that the admin typed once on
docs/desk.html (uploads/desk.json, only the admin can read it). Only the Tested strategies count here.

The message has scripts and amounts, so it goes only to a private Telegram chat, never to a group or channel, and its
text and the capital are never printed: the Actions log is public.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Runs after strategy_calls.py.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alert  # noqa: E402
import paper_calls as P  # noqa: E402

CAPITAL = 'uploads/desk.json'        # in the bucket 'data'
# the same numbers as SIDE in desk.html. need: closed Tested calls before real money or a verdict on a strategy
SIDE = {'sell': dict(risk=.3, max=4, need=20, n='હેજ સાથે સેલિંગ'), 'buy': dict(risk=.15, max=2, need=10, n='પ્રીમિયમ બાયિંગ')}
NAME = {'FLY': 'હેજ સાથે સ્ટ્રેડલ સેલ', 'CON': 'આયર્ન કોન્ડોર', 'BECS': 'બેર કૉલ સ્પ્રેડ', 'EXPW': 'સ્ટ્રેડલ બાય'}
WHY = {'T': '🎯 ટાર્ગેટ આવ્યો', 'S': '🛑 સ્ટોપલોસ આવ્યો', 'E': '⏱ સમય પૂરો'}
JUST = 25                            # minutes: a call closed this long before the update was closed by this run


def part(now):
    """which message this run sends"""
    t = now.strftime('%H:%M')
    return 'day' if '14:30' <= t < '15:20' else 'week' if now.weekday() == 4 and '15:25' <= t < '16:45' else 'hit'


def private(chat):
    """a chat with one person has a positive number as its id; groups are negative, channels negative or @name"""
    return chat.strip().isdigit()


def side(k):
    return 'sell' if k in ('FLY', 'CON', 'BECS') else 'buy'


def rs(v):
    """₹ with Indian commas"""
    s = '%d' % round(abs(v))
    head, tail = s[:-3], s[-3:]
    while head:
        head, tail = head[:-2], head[-2:] + ',' + tail
    return ('−' if v < 0 else '') + '₹' + tail


def audit(book):
    """({side: (closed Tested calls, average result in % of the max loss)}, strategies to stop)"""
    by, out = {}, {}
    for c in book['calls']:
        if c['st'] in 'TSE' and not book['rules'][c['k']][0] and c['mx']:
            by.setdefault(c['k'], []).append(100 * c['pnl'] / c['mx'])
    for sd in SIDE:
        v = [x for k, a in by.items() if side(k) == sd for x in a]
        out[sd] = (len(v), sum(v) / len(v) if v else None)
    return out, {k for k, v in by.items() if len(v) >= SIDE[side(k)]['need'] and sum(v) < 0}


def ready(sides, sd):
    """has this side passed the paper test?"""
    n, avg = sides[sd]
    return n >= SIDE[sd]['need'] and avg > 0


def lot_loss(c):
    """the most one lot can lose, with the costs of getting in and about the same again to get out"""
    return (c['mx'] + 2 * c['c0']) * c['lot'] if c.get('lot') else None


def legs(c):
    return '\n'.join('   %s %g %sE @ %.2f' % ('SELL' if q < 0 else 'BUY', k, cp, p) for q, cp, k, p in c['legs'])


def dmy(d):
    return '%s-%s' % (d[8:10], d[5:7])


def pick(book, mood, today, cap):
    """[(call, lots)] of today's calls that pass the own-money rule and fit the limits, as on desk.html"""
    off, used, out = audit(book)[1], {'sell': 0, 'buy': 0}, []
    tested = [c for c in book['calls'] if not book['rules'][c['k']][0] and c['st'] == 'O']
    for c in tested:
        if c['t'][:10] != today and c['by'] > today:
            used[side(c['k'])] += 1
    for c in tested:
        sd, loss = side(c['k']), lot_loss(c)
        if c['t'][:10] != today or not mood or (sd == 'sell' and mood == 'cheap') or c['k'] in off or not loss or used[sd] >= SIDE[sd]['max']:
            continue
        n = int(cap * SIDE[sd]['risk'] / 100 // loss)
        if n:
            used[sd] += 1
            out.append((c, n))
    return out


def message(kind, book, plan, cap, now):
    """the text, or '' when this run has nothing to say"""
    today = now.date().isoformat()
    tested = [c for c in book['calls'] if not book['rules'][c['k']][0]]
    sides, off = audit(book)
    if kind == 'week':
        lines = ['📒 અઠવાડિયાનો હિસાબ (પેપર)']
        for sd, (n, avg) in sides.items():
            lines.append('%s: %d કૉલ પૂરા (%d જોઈએ)%s' % (SIDE[sd]['n'], n, SIDE[sd]['need'], '' if avg is None else ', સરેરાશ %+.1f%%' % avg))
            lines.append('   ' + ('✅ પેપરની શરત પૂરી. સાચા પૈસાનો નિર્ણય તમારો.' if ready(sides, sd) else 'હમણાં ફક્ત પેપર, ઓર્ડર ન મૂકો.'))
        return '\n'.join(lines + ['⛔ નુકસાનમાં, બંધ: ' + NAME.get(k, k) for k in sorted(off)])

    upd = dt.datetime.strptime(book['updated'], '%Y-%m-%d %H:%M')
    just = [c for c in tested if c['st'] in WHY and c.get('xt') and 0 <= (upd - dt.datetime.strptime(c['xt'], '%Y-%m-%d %H:%M')).total_seconds() / 60 <= JUST]
    if kind == 'hit':
        just = [c for c in just if c['st'] in 'TS' and ready(sides, side(c['k']))]       # on paper there is nothing to do at once
    due = just + ([c for c in tested if c['st'] == 'O' and c['by'] <= today] if kind == 'day' else [])
    paper = [sd for sd in SIDE if not ready(sides, sd)]
    tag = lambda c: ' (પેપર)' if len(paper) == 1 and side(c['k']) in paper else ''       # both on paper: said once on top
    out = ['• %s, %s%s: %s' % (c['s'], NAME.get(c['k'], c['k']), tag(c), WHY.get(c['st'], WHY['E'])) for c in due]
    lines = ['🔻 3:25 સુધીમાં બંધ કરો:' if kind == 'day' else '🔻 હવે બંધ કરો:'] + out if out else []
    new = []
    if kind == 'day':
        mood = plan.get('mood') if plan.get('asof') == today else None
        new = pick(book, mood, today, cap) if cap else []
        if not cap:
            lines.append('કેપિટલ લખેલું નથી. એક વાર Company Desk પેજ પર લખો, પછી લોટ અહીં આવશે.')
        elif book.get('entry') != today:
            lines.append('આજના નવા કૉલ બન્યા નથી.')
        elif not new:
            lines.append('✋ આજે નવો ટ્રેડ નહીં: સારો મોકો નથી.')
        for c, n in new:
            lines.append('🔹 %s, %s%s: %d લોટ\n%s\n   વધુમાં વધુ નુકસાન %s · બહાર %s' % (c['s'], NAME.get(c['k'], c['k']), tag(c), n, legs(c), rs(n * lot_loss(c)), dmy(c['by'])))
        if new:
            lines.append('એન્ટ્રી 3:40 સુધી.')
    if not lines:
        return ''
    if (new or due) and len(paper) == 2:
        lines.insert(0, '📝 ફક્ત પેપર: ઓર્ડર ન મૂકો, તમારે કંઈ કરવાનું નથી.')
    elif any(tag(c) for c in due + [c for c, _ in new]):
        lines.insert(0, '📝 (પેપર) લખેલા ઓર્ડર ન મૂકો.')
    return '\n'.join(lines)


def capital():
    """the capital the admin typed on desk.html, or 0"""
    try:
        import store
        return float(json.loads(store.client().download(CAPITAL)).get('cap') or 0)
    except Exception as e:  # noqa: BLE001         not typed yet, or not readable: the message says so
        print('desk: no capital file', type(e).__name__)
        return 0


def main():
    now = dt.datetime.now(P.IST)
    b = P.storage()
    if not b:
        print('desk: no Supabase secrets, skipped')
        return
    book, plan = json.loads(b.download('strategy_calls.json')), json.loads(b.download('plan.json'))
    if book.get('updated', '')[:10] != now.date().isoformat():       # holiday or a failed run
        print('desk: no calls data of today')
        return
    kind = part(now)
    text = '\n\n'.join(t for t in [message(k, book, plan, capital() if k == 'day' else 0, now) for k in (('hit', 'week') if kind == 'week' else (kind,))] if t)
    if not text:
        print('desk: nothing to say in this run')
        return
    if not private(os.environ.get('TELEGRAM_CHAT_ID') or ''):
        print('desk: the Telegram chat is a group or channel (or not set), not sent')
        return
    print('desk: %s message sent: %s' % (kind, alert.send(text, '🏢 કંપની ડેસ્ક\n', log=False)))


if __name__ == '__main__':
    main()
