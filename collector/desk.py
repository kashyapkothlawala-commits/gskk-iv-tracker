"""Company Desk message on Telegram, three times a day from the IV run: after 9:30, 14:30 and 15:25.

Reads strategy_calls.json and plan.json from the private bucket. Only the Tested strategies count here. The message
holds counts only, never scripts, strikes or amounts: those are on docs/desk.html (admin). It goes only to a private
Telegram chat, never to a group or channel, and its text is not printed in the public Actions log.
Env: SUPABASE_URL, SUPABASE_SECRET_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Runs after strategy_calls.py.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alert  # noqa: E402
import paper_calls as P  # noqa: E402

PAGE = 'https://kashyapkothlawala-commits.github.io/gskk-iv-tracker/desk.html'
NEED = {'sell': 20, 'buy': 10}       # closed Tested calls before real money or a verdict on a strategy (same as desk.html)
NAME = {'sell': 'સેલિંગ', 'buy': 'બાયિંગ'}
MOOD = {'dear': '🟢 ઓપ્શન મોંઘા છે: હેજ સાથે વેચવાનો દિવસ', 'normal': '🟡 સામાન્ય દિવસ: ફક્ત સૌથી સારા ટ્રેડ',
        'cheap': '🔴 ઓપ્શન સસ્તા છે: વેચવાથી દૂર રહો'}


def part(now):
    """which message this run sends, or None"""
    t = now.strftime('%H:%M')
    return 'open' if '09:25' <= t < '10:20' else 'calls' if '14:30' <= t < '15:20' else 'close' if '15:25' <= t < '16:45' else None


def private(chat):
    """a chat with one person has a positive number as its id; groups are negative, channels negative or @name"""
    return chat.strip().isdigit()


def side(k):
    return 'sell' if k in ('FLY', 'CON', 'BECS') else 'buy'


def audit(book):
    """({side: (closed Tested calls, average result in % of the max loss)}, number of strategies to stop)"""
    by, out = {}, {}
    for c in book['calls']:
        if c['st'] in 'TSE' and not book['rules'][c['k']][0] and c['mx']:
            by.setdefault(c['k'], []).append(100 * c['pnl'] / c['mx'])
    for sd in NEED:
        v = [x for k, a in by.items() if side(k) == sd for x in a]
        out[sd] = (len(v), sum(v) / len(v) if v else None)
    return out, sum(len(v) >= NEED[side(k)] and sum(v) < 0 for k, v in by.items())


def message(kind, book, plan, now):
    today = now.date().isoformat()
    tested = [c for c in book['calls'] if not book['rules'][c['k']][0]]
    live = [c for c in tested if c['st'] == 'O']
    out = [c for c in live if c['by'] <= today]
    new = [c for c in tested if c['t'][:10] == today]
    mood = MOOD.get(plan.get('mood')) if plan.get('asof') == today else None
    # own-money rule, the same as on desk.html: no market answer = no trade, options cheap = nothing is sold
    fit = [c for c in new if mood and not (side(c['k']) == 'sell' and plan['mood'] == 'cheap')]
    lines = []
    if kind == 'open':
        lines = ['સવારનો પ્લાન', mood or 'આજનો માર્કેટ ડેટા હજુ નથી: ડેટા વગર ટ્રેડ નહીં',
                 '3:25 સુધીમાં બંધ કરવાના: %d · ચાલુ રાખવાના: %d' % (len(out), len(live) - len(out)), 'નવી એન્ટ્રી સવારે નહીં, 2:45 પછી.']
    elif kind == 'calls':
        lines = ['આજના કૉલ હજુ બન્યા નથી' if book.get('entry') != today else 'નિયમમાં પાસ નવા કૉલ: %d' % len(fit) if fit else 'આજે નવો ટ્રેડ નહીં: સારો મોકો નથી', mood or '',
                 '3:25 સુધીમાં બંધ કરવાના: %d' % len(out), 'કેટલા લોટ લેવા એ પેજ પર જુઓ.' if fit else '']
    else:
        done = [c for c in tested if (c.get('xt') or '')[:10] == today]
        lines = ['દિવસનો હિસાબ (પેપર)', 'બંધ થયેલા: %d, નફામાં %d · હજુ ચાલુ: %d' % (len(done), sum(c['pnl'] > 0 for c in done), len(live))]
        sides, stop = audit(book)
        for sd, (n, avg) in sides.items():
            lines.append('%s: %d કૉલ પૂરા (%d જોઈએ)%s, %s' % (NAME[sd], n, NEED[sd], '' if avg is None else ', સરેરાશ %+.1f%%' % avg,
                                                      'હમણાં ફક્ત પેપર' if n < NEED[sd] or avg <= 0 else 'પેપરની શરત પૂરી, નિર્ણય તમારો'))
        if stop:
            lines.append('⛔ નુકસાનમાં, બંધ કરવા જેવી સ્ટ્રેટેજી: %d' % stop)
        lines.append('આજનો સાચો P&L પેજ પર લખો.')
    return '\n'.join([x for x in lines if x] + [PAGE])


def main():
    now = dt.datetime.now(P.IST)
    kind = part(now)
    b = P.storage() if kind else None
    if not b:
        print('desk: no message in this run')
        return
    book, plan = json.loads(b.download('strategy_calls.json')), json.loads(b.download('plan.json'))
    if book.get('updated', '')[:10] != now.date().isoformat():       # holiday or a failed run
        print('desk: no calls data of today')
        return
    if not private(os.environ.get('TELEGRAM_CHAT_ID') or ''):
        print('desk: the Telegram chat is a group or channel (or not set), not sent')
        return
    print('desk: %s message sent: %s' % (kind, alert.send(message(kind, book, plan, now), '🏢 કંપની ડેસ્ક: ', log=False)))


if __name__ == '__main__':
    main()
