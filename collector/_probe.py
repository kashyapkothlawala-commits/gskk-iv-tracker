import datetime as dt,collections,insider,live_feed,bse
nse=live_feed.Nse()
f=lambda d:d.strftime('%d-%m-%Y')
print('START')
for y,m in ((2022,9),(2023,3),(2024,3),(2025,3),(2025,9),(2026,3),(2026,6),(2026,9),(2026,10),(2026,11),(2026,12)):
    a=dt.date(y,m,1); b=dt.date(y,m,20); j=nse.json(insider.URL%(f(a),f(b))); print(a,nse.last,len((j or {}).get('data') or []),[k for k in (j or {})],len(insider.parse(j or {})))
for u in ('https://www.nseindia.com/api/corporates-pit?','https://www.nseindia.com/api/corporates-pit?index=equities','https://www.nseindia.com/api/corporates-pit?index=equities&symbol=RELIANCE','https://www.nseindia.com/api/corporate-insider-trading?index=equities&from_date=01-12-2026&to_date=20-12-2026','https://www.nseindia.com/api/corporates-pledgedata?index=equities'):
    j=nse.json(u); d=j.get('data') if isinstance(j,dict) else j; print(u[28:],nse.last,len(d or []),str((d or [None])[0])[:500])
s=bse.session()
for ep,kw in (('InsiderTrade15/w',dict(fromdate='20261214',todate='20261222',scripcode='')),('Insidertrading15/w',dict(fromdate='20261214',todate='20261222',scripcode='')),('InsiderTrade15/w',dict(fromdate='20220301',todate='20220310',scripcode=''))):
    try: j=bse.get(s,ep,**kw); d=j.get('Table') if isinstance(j,dict) else j; print(ep,type(j).__name__,len(d or []),str((d or [None])[0])[:700])
    except Exception as e: print(ep,repr(e)[:200])
j=nse.json('https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=21-12-2026&to_date=22-12-2026'); d=j if isinstance(j,list) else (j or {}).get('data') or []
x=[a for a in d if any(w in ((a.get('desc') or '')+(a.get('attchmntText') or '')).lower() for w in ('insider','sast','pledge','reg. 29','encumb'))]
print('ann',len(d),len(x)); [print(a.get('symbol'),a.get('desc'),'|',(a.get('attchmntText') or '')[:200]) for a in x[:12]]
