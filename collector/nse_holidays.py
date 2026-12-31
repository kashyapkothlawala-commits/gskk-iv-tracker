"""NSE trading holidays kept in the code, for when NSE's holiday API does not answer or does not have the year yet.
Add the next year when NSE publishes its circular (end of December), here and in HOLIDAYS of docs/common.js."""
import datetime as dt

# weekday holidays, F&O segment. 2027: circular NSE/FAOP/78112 of 22-12-2026 (29-10-2027 is Diwali: only Muhurat trading)
KNOWN = {2027: '01-26 03-10 03-22 03-26 04-14 04-15 04-19 05-17 06-16 10-29'}


def fill(days, *years):
    """add the kept holidays of each year that NSE's own list (days, a set of dates) says nothing about"""
    have = {d.year for d in days}
    for y in years:
        if y not in have:
            days.update(dt.date.fromisoformat(f'{y}-{x}') for x in KNOWN.get(y, '').split())
    return days
