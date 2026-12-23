"""Public insider data only: SEBI insider-trading (PIT) disclosures that companies file with NSE.

fetch(nse, from, to) -> [[symbol, filed 'YYYY-MM-DD HH:MM', side, who, ₹ crore, mode]]
  side  B = bought in the market, S = sold in the market, P = shares pledged
Only trades that say something about the insider's view are kept: market purchases / sales and pledges by
promoters, directors and key managers. ESOPs, gifts, off-market transfers inside the family are left out.
"""
import datetime as dt
import re

URL = 'https://www.nseindia.com/api/corporates-pit?index=equities&from_date=%s&to_date=%s'
WHO = re.compile(r'promoter|director|key manager|kmp', re.I)


def num(v):
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return 0.0


def when(v):
    for fmt in ('%d-%b-%Y %H:%M', '%d-%b-%Y %H:%M:%S', '%d-%b-%Y'):
        try:
            return dt.datetime.strptime((v or '').strip(), fmt)
        except ValueError:
            pass
    return None


def parse(j):
    out = {}
    for x in (j.get('data') if isinstance(j, dict) else j) or []:
        sym, t = (x.get('symbol') or '').strip().upper(), when(x.get('date'))
        who, mode, kind = x.get('personCategory') or '', x.get('acqMode') or '', x.get('tdpTransactionType') or ''
        if not sym or not t or not WHO.search(who) or 'equity' not in (x.get('secType') or 'equity').lower():
            continue
        if re.search(r'pledge', mode + ' ' + kind, re.I):
            side = None if re.search(r'revo|release', mode + ' ' + kind, re.I) else 'P'
        elif re.search(r'market', mode, re.I) and not re.search(r'off', mode, re.I):
            side = 'B' if re.search(r'purchase|buy', mode + ' ' + kind, re.I) else 'S'
        else:
            side = None
        cr = num(x.get('secVal')) / 1e7
        if side and cr > 0:     # the same trade is sometimes filed twice: the key keeps one
            out[(sym, side, x.get('acqName'), x.get('acqfromDt'), x.get('acqtoDt'), round(cr, 3))] = [
                sym, t.strftime('%Y-%m-%d %H:%M'), side, 'promoter' if 'romoter' in who else 'director', round(cr, 2), mode]
    return sorted(out.values(), key=lambda r: r[1])


def fetch(nse, a, b):
    j = nse.json(URL % (a.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y')))
    return None if j is None else parse(j)
