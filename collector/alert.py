"""Alerts to the admin on Telegram (same TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID secrets as the live results watch).

  python collector/alert.py "text"     -> send this message
  python collector/alert.py --slots    -> after the market: say which IV slots of today were not saved
Without the secrets nothing is sent (the message is only printed), and an alert never fails a run.
"""
import datetime as dt
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SENT = os.path.join(ROOT, 'docs', 'data', 'alert_slots.json')   # the last 'IV not saved' message
SLOTS = ['09:30', '10:30', '11:30', '12:00', '12:30', '13:30', '14:30', '15:25']


def send(text, tag='⚠ GSKK VolEdge: ', log=True):
    print('alert:', text if log else '(private text)')
    tok = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip().strip('"\'').strip()
    tok = tok[3:] if tok.lower().startswith('bot') else tok
    chat = (os.environ.get('TELEGRAM_CHAT_ID') or '').strip()
    if not tok or not chat:
        print('alert: no Telegram secrets, not sent')
        return False
    try:
        r = requests.post('https://api.telegram.org/bot%s/sendMessage' % tok, timeout=20,
                          data={'chat_id': chat, 'text': tag + text, 'disable_web_page_preview': 'true'})
        return r.status_code == 200
    except requests.RequestException as e:
        print('alert: telegram failed', type(e).__name__)
        return False


def readings(sym, key, day):
    try:
        with open(os.path.join(ROOT, 'docs', 'data', 'sym', sym + '.json')) as f:
            return {ts[11:16] for ts, _ in json.load(f).get(key, []) if ts[:10] == day}
    except Exception:
        return set()


def check_slots():
    now = dt.datetime.now(IST)
    if now.weekday() >= 5:
        return
    day = now.date().isoformat()
    done = readings('NIFTY', 'iv', day)
    # a trading day has today's NIFTY daily candle (saved by fetch_prices.py before this check)
    traded = False
    try:
        with open(os.path.join(ROOT, 'docs', 'data', 'px', 'NIFTY.json')) as f:
            traded = any(r[0][:10] == day for r in json.load(f).get('d', []))
    except Exception:
        pass
    miss = [s for s in SLOTS if s not in done]
    if not done and not traded:
        print('alert: no IV and no price today, market holiday')
        return
    if miss:
        # the daily run comes 3-4 times a day: the same message goes out only once (the note is kept with the data)
        note = {'day': day, 'miss': miss}
        try:
            with open(SENT) as f:
                if json.load(f) == note:
                    print('alert: already sent today for slot', ', '.join(miss))
                    return
        except (OSError, ValueError):
            pass
        if send('IV not saved today (%s) for slot %s. Saved: %s.' % (day, ', '.join(miss), ', '.join(sorted(done)) or 'none')):
            with open(SENT, 'w') as f:
                json.dump(note, f)
    else:
        print('alert: all %d IV slots saved for %s' % (len(SLOTS), day))


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--slots']:
            check_slots()
        else:
            send(' '.join(sys.argv[1:]))
    except Exception as e:  # noqa: BLE001
        print('alert failed', repr(e))
