// Option maths shared by the calculator and the strategy wizard (Black-Scholes, r = 0, same as strategy.html)
const OM={
  ncdf(x){const t=1/(1+.2316419*Math.abs(x)),d=.3989423*Math.exp(-x*x/2),p=d*t*(.3193815+t*(-.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return x>0?1-p:p},
  npdf:x=>Math.exp(-x*x/2)/Math.sqrt(2*Math.PI),
  // t 'CE' / 'PE' / 'FU', S price, K strike, T years, v IV as a fraction -> price and greeks (theta per day, vega per 1 % IV)
  bs(t,S,K,T,v){
    if(t==='FU')return {p:S,d:1,g:0,th:0,ve:0};
    if(T<=1e-6||v<=0){const p=Math.max(0,t==='CE'?S-K:K-S);return {p,d:t==='CE'?(S>K?1:0):(S<K?-1:0),g:0,th:0,ve:0}}
    const sq=Math.sqrt(T),d1=(Math.log(S/K)+v*v*T/2)/(v*sq),d2=d1-v*sq,n=OM.npdf(d1);
    const p=t==='CE'?S*OM.ncdf(d1)-K*OM.ncdf(d2):K*OM.ncdf(-d2)-S*OM.ncdf(-d1);
    return {p,d:t==='CE'?OM.ncdf(d1):OM.ncdf(d1)-1,g:n/(S*v*sq),th:-S*n*v/(2*sq)/365,ve:S*n*sq/100}},
  // years from a date (yyyy-mm-dd, 15:30 IST) to an expiry date
  years(exp,from){if(!exp)return 0;const e=new Date(exp+'T15:30:00+05:30'),s=from?new Date(from+'T15:30:00+05:30'):new Date();return Math.max(0,(e-s)/(365*864e5))},
  guessGap:p=>p<100?1:p<250?2.5:p<500?5:p<1000?10:p<2500?20:p<5000?50:100,
  money(v){if(v===Infinity||v===-Infinity)return L('Unlimited','અનલિમિટેડ');const r=Math.round(v);return (r<0?'-':'')+'₹'+Math.abs(r).toLocaleString('en-IN')},
  // load price, IV, expiry, lot size and strike gap of every script (same sources as the strategy builder)
  async load(){const [l,s,c]=await Promise.all([getJSON('data/latest.json'),getJSON('data/scanner.json').catch(()=>({rows:[]})),getJSON('data/contracts.json').catch(()=>({c:{}}))]);
    const SC={};s.rows.forEach(r=>SC[r.s]=r);const CT=c.c||{},out={};
    l.rows.forEach(r=>{if(r.s==='INDIAVIX')return;const k=CT[r.s]||{},sc=SC[r.s]||{},px=r.px?Object.values(r.px):[];
      const spot=k.px||sc.spot||px.at(-1)||0;if(!spot)return;
      out[r.s]={s:r.s,spot,iv:r.iv||20,exp:k.exp||sc.exp||'',lot:k.lot||null,gap:k.gap||OM.guessGap(spot),ivp:r.ivp,res:r.res}});
    return {updated:l.updated,ctx:out}}
};
