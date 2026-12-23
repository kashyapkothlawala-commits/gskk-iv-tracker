# temporary read-only check on the real data: counts only, nothing is uploaded
import collections,datetime as dt,json,os,strategy_calls as S,paper_calls as P
sig=S.read(os.path.join(S.DATA,'signals.json'));print('DRY asof',sig['asof'],'updated',sig['updated'],'expiry week',sig['expiry_week'])
now=dt.datetime.fromisoformat(sig['asof']+' 15:40').replace(tzinfo=P.IST)
xs,sig,td=S.scripts(now);news,deal,ins,ok=S.outside(now)
print('scripts',len(xs),'news',len(news),'bad',sum(bool(v['bad']) for v in news.values()),'pit',sum(bool(v['pit']) for v in news.values()),'deals',len(deal),'insiders',len(ins),ok)
print('ratio',sorted(round(x['r'],2) for x in xs)[::max(1,len(xs)//8)],'calm',sum(not x['wake'] for x in xs),'dir',collections.Counter(x['dir'] for x in xs))
print(collections.Counter((c or 'none:'+str(k)) for c,k in (S.choose(x,news,deal,ins) for x in xs)))
ch=lambda s:S.read(os.path.join(S.CHAIN_DIR,S.safe(s)+'.json'))
print('chain times',collections.Counter((ch(x['s']) or {}).get('t') for x in xs).most_common(3))
lots=(S.read(os.path.join(S.DATA,'contracts.json')) or {}).get('c') or {}
sig=dict(sig,expiry_week=False);S.P.ENTRY_FROM='00:00'
real=collections.Counter()
for x in xs:
    c=ch(x['s'])
    if c and c.get('spot'):
        real['chains']+=1
        real['balanced']+=S.balance(c)>=S.BAL
        for code in S.RULES: real[code]+=bool(S.build(code,c,x['iv']/100))
print('legs can be built',dict(real))
S.exit_day=lambda *a:dt.date(2026,12,28)
b={'calls':[]};print(S.open_new(b,xs,sig,td,ch,lots,news,deal,ins,now),collections.Counter(c['k'] for c in b['calls']),'lots',sum(bool(c['lot']) for c in b['calls']),'reward/risk',[round(c['mp']/c['mx'],2) if c['mp'] else None for c in b['calls']])

S.EXP,S.CHEAP=0.95,0.75
b={'calls':[]};print('loosened',collections.Counter((c or 'none:'+str(k)) for c,k in (S.choose(x,news,deal,ins) for x in xs)))
print(S.open_new(b,xs,sig,td,ch,lots,news,deal,ins,now),collections.Counter(c['k'] for c in b['calls']),'lots',sum(bool(c['lot']) for c in b['calls']),'reward/risk',[round(c['mp']/c['mx'],2) if c['mp'] else None for c in b['calls']],'bytes',len(json.dumps(b)))
print('mark now, % of max loss',[round(100*S.mark(c,ch(c['s']),c['iv']/100)[0]/c['mx'],1) for c in b['calls']])
