"""Start the next IV run from the end of this one (GitHub Actions workflow_dispatch).

GitHub's own schedule is not reliable: on 21-12-2026 both 9:30 triggers were skipped. A dispatched run
starts within seconds, so every IV run starts the run for the next slot of the day, and after the
last slot (15:25) it starts the daily run (prices, movement, jodi) at 15:45. The cron triggers in the
workflow only have to start the chain once a day; a run that finds its slot already saved stops.
Needs GH_TOKEN (the workflow's own token with actions: write) and GITHUB_REPOSITORY.
"""
import datetime as dt
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_iv import IST, SLOTS, LATE_OK, EARLY_MAX, mins, slots_done  # noqa: E402

DAILY_AT = '15:45'


def dispatch(workflow):
    repo, tok = os.environ.get('GITHUB_REPOSITORY'), os.environ.get('GH_TOKEN')
    if not repo or not tok:
        print('next_run: no GH_TOKEN / GITHUB_REPOSITORY'); return False
    r = requests.post('https://api.github.com/repos/%s/actions/workflows/%s/dispatches' % (repo, workflow), timeout=30,
                      headers={'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json'},
                      json={'ref': os.environ.get('GITHUB_REF_NAME') or 'main'})
    print('next_run: started', workflow, r.status_code, r.text[:200])
    return r.status_code == 204


def main():
    now = dt.datetime.now(IST)
    if now.weekday() >= 5:
        print('next_run: weekend'); return
    n = mins(now.strftime('%H:%M'))
    done = slots_done(now.date())
    left = [s for s in SLOTS if s not in done and mins(s) + LATE_OK >= n]
    if left:
        s = left[0]
        if mins(s) - n <= EARLY_MAX:
            dispatch('collect-iv.yml')
        else:
            print('next_run: next slot %s is too far away, the schedule starts it' % s)
        return
    # all slots of the day are behind us: start the daily run after the close
    if n > mins('16:30') or n < mins('15:00'):
        print('next_run: no slot left today'); return
    wait = (mins(DAILY_AT) - n) * 60 - now.second
    if wait > 0:
        print('next_run: waiting %d s to start the daily run at %s' % (wait, DAILY_AT))
        time.sleep(wait)
    dispatch('daily.yml')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print('next_run failed', repr(e))
