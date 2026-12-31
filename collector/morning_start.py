"""Make sure the 09:30 IV run (and Market Eye) is going before the market opens.

GitHub's schedule can be more than an hour late: on 28-12-2026 the 9:30 run came at 09:52 and on 29-12-2026
at 10:41, so the 09:30 IV was not saved. A dispatched run starts within seconds. This job is started in the
early morning (morning-start.yml: its own schedule, and the hourly news run from 05:00 IST), waits here, and
  from 08:35 IST starts collect-iv.yml (that run waits for 09:30 itself),
  from 08:55 IST starts live.yml (Market Eye) and mcx-live.yml (MCX Live IV; its 08:47 and 09:07 did not come on 31-12-2026).
It then looks every 2 minutes until 09:44, and starts a run again when none is going.
Only the standard library is used. Needs GH_TOKEN (actions: write) and GITHUB_REPOSITORY. DRY_RUN=1: print only.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.request

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
OPEN_FROM = 5 * 60            # a run before 05:00 IST stops (GitHub ends a job after 6 hours)
IV_FROM = 8 * 60 + 35         # collect-iv.yml accepts a start up to 70 min before its slot
EYE_FROM = 8 * 60 + 55
SLOT = 9 * 60 + 30
END = 9 * 60 + 44             # the 09:30 slot may be saved until 09:45
GAP = 120


def now_ist():
    return dt.datetime.now(IST)


def minute(t):
    return t.hour * 60 + t.minute


def api(method, path, body=None):
    req = urllib.request.Request(
        'https://api.github.com/repos/%s/actions/workflows/%s' % (os.environ['GITHUB_REPOSITORY'], path), method=method,
        data=json.dumps(body).encode() if body else None,
        headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Accept': 'application/vnd.github+json',
                 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        txt = r.read()
    return json.loads(txt) if txt else {}


def runs(workflow):
    return api('GET', workflow + '/runs?per_page=30').get('workflow_runs', [])


def start(workflow):
    if os.environ.get('DRY_RUN'):
        print('would start', workflow); return
    api('POST', workflow + '/dispatches', {'ref': 'main'})
    print('started', workflow)


def going(rs):
    return any(r['status'] != 'completed' for r in rs)


def slot_over(rs, now):
    """a good IV run that ended after 09:30 today: the slot is saved, or the market is closed today"""
    for r in rs:
        end = dt.datetime.fromisoformat(r['updated_at'].replace('Z', '+00:00')).astimezone(IST)
        if r['conclusion'] == 'success' and end.date() == now.date() and minute(end) >= SLOT:
            return True
    return False


def step(now):
    """one look; True = the morning's work is finished"""
    m = minute(now)
    if m >= IV_FROM:
        rs = runs('collect-iv.yml')
        if slot_over(rs, now):
            print('the 09:30 run is finished'); return True
        if going(rs):
            print(now.strftime('%H:%M'), 'IV run is going')
        else:
            start('collect-iv.yml')
    if m >= EYE_FROM and not going(runs('live.yml')):
        start('live.yml')
    if m >= EYE_FROM and not going(runs('mcx-live.yml')):
        start('mcx-live.yml')
    return False


def main():
    now = now_ist()
    if now.weekday() >= 5 or not OPEN_FROM <= minute(now) <= END:
        print('nothing to do at', now.strftime('%a %H:%M')); return
    wait = (IV_FROM - minute(now)) * 60 - now.second
    if wait > 0:
        print('waiting %d s for 08:35 IST' % wait)
        time.sleep(wait)
    while minute(now_ist()) <= END:
        try:
            if step(now_ist()):
                return
        except Exception as e:  # noqa: BLE001  (GitHub API hiccup: look again in 2 minutes)
            print('look failed:', repr(e))
        time.sleep(GAP)


if __name__ == '__main__':
    sys.exit(main())
