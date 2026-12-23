import datetime as dt,collections,insider,live_feed
n=[v for k,v in vars(live_feed).items() if isinstance(v,type) and hasattr(v,'json')]
print('classes',[c.__name__ for c in n]); nse=n[0]()
for a,b in ((dt.date(2026,12,14),dt.date(2026,12,23)),(dt.date(2022,3,1),dt.date(2022,3,31))):
    j=nse.json(insider.URL%(a.strftime('%d-%m-%Y'),b.strftime('%d-%m-%Y')))
    d=(j or {}).get('data') if isinstance(j,dict) else j
    print(a,b,type(j).__name__,len(d or []))
    if d:
        print(d[0]); print(collections.Counter((x.get('acqMode'),x.get('tdpTransactionType')) for x in d).most_common(12)); print(collections.Counter(x.get('personCategory') for x in d).most_common(8)); r=insider.parse(j); print('kept',len(r),r[:3])
for u in ('https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType=bulk_deals&from=01-12-2026&to=22-12-2026','https://www.nseindia.com/api/historical/bulk-deals?from=01-12-2026&to=22-12-2026'):
    j=nse.json(u); d=(j or {}).get('data') if isinstance(j,dict) else j; print(u[36:70],type(j).__name__,len(d or []),(d or [None])[0])
