// "Paper calls" tab of the IV Signals page. Shown only to the admin; the calls themselves are in the private
// 'owner' bucket (supabase/setup.sql part 8), so a member cannot read them even by calling the storage directly.
ready.then(()=>{
  if(!SB||!ACCESS||ACCESS.plan!=='admin')return;
  const main=document.querySelector('main'),rest=[...main.children];
  const st=document.createElement('style');st.textContent=`.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;padding:12px 14px}
  .kpis div{border:1px solid var(--line);border-radius:10px;padding:8px 12px;font-size:12px;color:var(--mute)}.kpis b{display:block;font-size:20px;color:var(--ink)}
  .kpis b.up{color:var(--up)}.kpis b.down{color:var(--down)}#pc ol,#pc ul{margin:0;padding:6px 14px 14px 34px;display:grid;gap:7px;line-height:1.5}
  #pc summary{cursor:pointer;font-weight:700;font-size:15px;padding:12px 14px}#pc .leg{white-space:nowrap;font-size:12.5px}
  #pcsql{display:block;margin:0 14px 12px;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--soft);font:12px ui-monospace,Consolas,monospace;white-space:pre-wrap}`;
  document.head.append(st);
  const bar=document.createElement('div');bar.className='tabs card';
  bar.innerHTML=`<button data-t="sig">${L('Signals','સિગ્નલ')}</button><button data-t="paper">${L('📝 Paper calls (only you)','📝 પેપર કૉલ (ફક્ત તમે)')}</button>`;
  const pc=document.createElement('div');pc.id='pc';pc.style.cssText='display:none;gap:16px';main.prepend(bar,pc);
  const show=t=>{const p=t==='paper';bar.querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.dataset.t===t));
    rest.forEach(e=>e.classList.toggle('pchide',p));pc.style.display=p?'grid':'none';
    history.replaceState(null,'',p?'#paper':location.pathname+location.search);if(p)load()};
  st.textContent+='.pchide{display:none!important}';
  bar.onclick=e=>{const t=e.target.dataset.t;if(t)show(t)};

  const SQL=`insert into storage.buckets (id, name, public) values ('owner', 'owner', false)
  on conflict (id) do update set public = false;
drop policy if exists "owner: admin reads" on storage.objects;
create policy "owner: admin reads" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and public.is_admin());`;
  const rs=v=>v==null?'–':`<span class="${v>0?'up':v<0?'down':''}">${v<0?'−':v>0?'+':''}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}</span>`;
  const px=v=>(+v).toFixed(2);
  const when=t=>dmy(t)+' '+t.slice(11);
  const WHY={T:['🎯 '+L('Target','ટાર્ગેટ'),'up'],S:['🛑 '+L('Stop loss','સ્ટોપલોસ'),'down'],E:['⏱ '+L('Time over','સમય પૂરો'),'mute'],
    X:['⚠ '+L('Check by hand (split / bonus?)','જાતે ચેક કરો (સ્પ્લિટ / બોનસ?)'),'mute']};
  const NOTE={ok:'',nosignal:L('No script met the rule in the last run.','છેલ્લા રનમાં કોઈ સ્ક્રિપ્ટમાં નિયમ લાગુ પડ્યો નથી.'),
    expiry:L('Expiry week: no new calls. They start again after expiry.','એક્સપાયરી વીક: નવા કૉલ બંધ છે. એક્સપાયરી પછી ફરી શરૂ થશે.'),
    panic:L('More than 40 scripts gave the signal together: market panic, so no new call today.','એક સાથે 40 થી વધુ સ્ક્રિપ્ટમાં સિગ્નલ: માર્કેટમાં પેનિક છે, એટલે આજે નવો કૉલ નહીં.'),
    early:L('A signal is there. New calls open only in the 2:30 and 3:25 runs.','સિગ્નલ છે. નવા કૉલ ફક્ત 2:30 અને 3:25 ના રનમાં બને છે.'),
    full:L('The limit is reached (5 new a day, 10 open).','મર્યાદા પૂરી થઈ (રોજ 5 નવા, 10 ચાલુ).'),
    held:L('Every script with a signal already has a call, or its prices are not good enough.','સિગ્નલવાળી દરેક સ્ક્રિપ્ટમાં કૉલ ચાલુ છે, અથવા તેના ભાવ બરાબર નથી.'),
    noprice:L('A signal is there, but its options did not trade enough for a true price.','સિગ્નલ છે, પણ તેના ઓપ્શનમાં સાચો ભાવ મળે એટલું ટ્રેડિંગ નથી.')};
  const legs=c=>c.legs.map(([q,t,k,p])=>`<div class="leg"><b class="${q<0?'down':'up'}">${q<0?'SELL':'BUY'}</b> ${f(k)} ${t}E @ ${px(p)}</div>`).join('');
  const lot=c=>c.lot||null;
  // everything on the page is for 1 lot; a script without a known lot size shows no rupee value
  const view=c=>{const m=c.m.at(-1),p=c.st==='O'?(m?m[2]:null):c.pnl;
    return {s:c.s,t:c.t,xt:c.xt,by:c.by,legs:c,iv:c.iv,ivp:c.ivp,rs:p==null||!lot(c)?null:p*c.lot,pc:p==null?null:100*p/c.mx,
      tg:lot(c)&&c.tg*c.lot,sl:lot(c)&&-c.sl*c.lot,mx:lot(c)&&-c.mx*c.lot,st:c.st,est:m&&m[3],at:m?m[0]:c.t,spot:c.spot,now:m?m[1]:c.spot,lot:c.lot}};
  const pcf=v=>v==null?'–':sgn(+v.toFixed(1));
  const base=[['s',L('Script','સ્ક્રિપ્ટ'),(v,r)=>`<b style="font-size:15px">${escH(v)}</b><div class="mute" style="font-size:11.5px">${L('lot','લોટ')} ${r.lot||'?'}</div>`,'l'],
    ['t',L('Entry','એન્ટ્રી'),(v,r)=>`${when(v)}<div class="mute" style="font-size:11.5px">₹${f(r.spot)} · IV ${f(r.iv)} · IVP ${f(r.ivp)}%</div>`,'l'],
    ['legs',L('Call (4 legs)','કૉલ (4 લેગ)'),legs,'l']];
  const openC=[...base,['rs',L('P&amp;L now','અત્યારે P&amp;L'),(v,r)=>`<b>${rs(v)}</b>${r.est?` <span class="mute" title="${L('Some options did not trade, so the price is an estimate','અમુક ઓપ્શનમાં ટ્રેડ નથી થયો, એટલે ભાવ અંદાજ છે')}">≈</span>`:''}<div class="mute" style="font-size:11.5px">${when(r.at)}</div>`],
    ['tg',L('Target','ટાર્ગેટ'),rs],['sl',L('Stop loss','સ્ટોપલોસ'),rs],['mx',L('Most it can lose','વધુમાં વધુ નુકસાન'),rs],['by',L('Exit by','છેલ્લો દિવસ'),dmy],
    ['now',L('Price now','અત્યારે ભાવ'),f]];
  const doneC=[...base,['xt',L('Exit','એક્ઝિટ'),when,'l'],['st',L('Result','પરિણામ'),v=>`<b class="${WHY[v][1]}">${WHY[v][0]}</b>`,'l'],
    ['rs','P&amp;L',(v,r)=>r.st==='X'?'–':`<b>${rs(v)}</b>`],['pc',L('% of max loss','મહત્તમ નુકસાનના %'),(v,r)=>r.st==='X'?'–':pcf(v),'',L('Profit or loss compared with the most this call could lose','આ કૉલમાં વધુમાં વધુ જેટલું નુકસાન થઈ શકે તેની સામે નફો કે નુકસાન')]];

  async function load(){
    const {data,error}=await SB.storage.from('owner').download('paper_calls.json',{cacheNonce:Date.now()});
    if(error){const ref=(CFG.SUPABASE_URL.match(/\/\/([^.]+)/)||[])[1];
      pc.innerHTML=`<section class="card"><h2 class="sec">${L('One-time setup, or no run yet','એક વારનું સેટઅપ બાકી, અથવા હજુ રન થયો નથી')}</h2><ol>
        <li>${L('Copy the text below.','નીચેનું લખાણ કૉપી કરો.')} <button id="pccp">${L('Copy','કૉપી')}</button></li>
        <li><a href="https://supabase.com/dashboard/project/${ref}/sql/new" target="_blank" rel="noopener">Supabase → SQL Editor</a> ${L('opens. Paste it and press Run.','ખુલશે. ત્યાં પેસ્ટ કરીને Run દબાવો.')}</li>
        <li>${L('Come back and refresh this page. If you already did this, the calls appear after the next IV run.','પાછા આવીને આ પેજ રિફ્રેશ કરો. આ કરી લીધું હોય તો આગલા IV રન પછી કૉલ દેખાશે.')}</li></ol>
        <code id="pcsql"></code><div class="note">${L('This rule lets only the admin login read the calls. Until it is run, nobody can read them.','આ નિયમથી ફક્ત એડમિન લૉગિન કૉલ જોઈ શકે છે. તે રન ન થાય ત્યાં સુધી કોઈ જોઈ શકતું નથી.')}</div></section>`;
      $('pcsql').textContent=SQL;$('pccp').onclick=()=>navigator.clipboard.writeText(SQL).then(()=>$('pccp').textContent='✓');return}
    const d=JSON.parse(await data.text()),all=d.calls.map(view),op=all.filter(c=>c.st==='O'),dn=all.filter(c=>c.st!=='O'),cnt=dn.filter(c=>c.st!=='X');
    const win=cnt.filter(c=>c.pc>0),sum=a=>a.reduce((x,c)=>x+(c.rs||0),0),b=d.bt,R=d.rule;
    const k=(v,l,c='')=>`<div><b class="${c}">${v}</b>${l}</div>`,tot=sum(cnt);
    const row=(l,x)=>x?`<tr><td class="l">${l}</td><td>${x.n}</td><td><b>${x.win}%</b></td><td>${pcf(x.avg)}</td><td>${pcf(x.avgw)}</td><td>${pcf(x.avgl)}</td><td>${pcf(x.worst)}</td><td>${x.days}</td></tr>`:'';
    pc.innerHTML=`<div class="edu" role="note" style="margin:0"><b>${L('📝 Paper only','📝 ફક્ત પેપર')}</b>${L('No order is placed and no money is used. Watch it for 1 to 2 months first. Only the admin login can see this tab.','કોઈ ઓર્ડર મુકાતો નથી અને પૈસા વપરાતા નથી. પહેલા 1 થી 2 મહિના ફક્ત જુઓ. આ ટેબ ફક્ત એડમિન લૉગિનમાં દેખાય છે.')}</div>
      <section class="card"><div class="kpis">
        ${k(op.length,L('open calls','ચાલુ કૉલ'))}${k(cnt.length,L('closed calls','પૂરા થયેલા કૉલ'))}
        ${k(cnt.length?Math.round(100*win.length/cnt.length)+'%':'–',L('won','જીત')+` (${win.length} / ${cnt.length})`)}
        ${k(cnt.length?rs(tot):'–',L('total of closed calls','પૂરા થયેલાનો કુલ'))}
        ${k(op.length?rs(sum(op)):'–',L('open calls now','ચાલુ કૉલ અત્યારે'))}
        ${k(cnt.length?rs(Math.min(0,...cnt.map(c=>c.rs||0))):'–',L('biggest loss','સૌથી મોટું નુકસાન'))}</div>
        <div class="note" style="padding-top:0">${L('For 1 lot each, after estimated costs. Last run: ','દરેકમાં 1 લોટ પ્રમાણે, અંદાજિત ખર્ચ બાદ કરીને. છેલ્લો રન: ')}${when(d.updated)}.${cnt.length<30?' '+L('Fewer than 30 closed calls: too few to judge the rule.','30 થી ઓછા પૂરા થયેલા કૉલ: નિયમ વિશે નક્કી કરવા માટે ઓછા છે.'):''}</div></section>
      <section class="card"><h2 class="sec">${L('Open calls','ચાલુ કૉલ')}</h2><div class="note" style="padding-bottom:0">${NOTE[d.note]||''}</div><div class="wrap"><table id="pco"></table></div></section>
      <section class="card"><h2 class="sec">${L('Every closed call, wins and losses','પૂરા થયેલા બધા કૉલ, જીત અને હાર બંને')}</h2><div class="wrap"><table id="pcd"></table></div></section>
      <section class="card"><details open><summary>${L('How to use this','આ કેવી રીતે વાપરવું')}</summary><ol>
        <li>${L('<b>What it is:</b> when a script\'s IV is in the top 5% of its year, its options are expensive. The call sells them and earns if the price stays calm and IV cools down.','<b>આ શું છે:</b> સ્ક્રિપ્ટની IV વર્ષના ટોપ 5% માં હોય ત્યારે તેના ઓપ્શન મોંઘા હોય છે. કૉલ તે વેચે છે, અને ભાવ શાંત રહે કે IV ઘટે તો કમાય છે.')}</li>
        <li>${L('<b>4 legs:</b> SELL one call and one put near the price, BUY one call and one put further away. The two BUY legs are the hedge: they fix the most you can lose.','<b>4 લેગ:</b> ભાવની નજીક એક કૉલ અને એક પુટ SELL, અને દૂર એક કૉલ અને એક પુટ BUY. બે BUY લેગ હેજ છે: તેનાથી વધુમાં વધુ નુકસાન નક્કી થઈ જાય છે.')}</li>
        <li>${L(`<b>When it closes:</b> target = half of the premium received, stop loss = ${R.stop} times the premium, or time over (${R.hold} trading days, or the day before expiry).`,`<b>ક્યારે બંધ થાય:</b> ટાર્ગેટ = મળેલા પ્રીમિયમના અડધા, સ્ટોપલોસ = પ્રીમિયમના ${R.stop} ગણા, અથવા સમય પૂરો (${R.hold} ટ્રેડિંગ દિવસ, અથવા એક્સપાયરીનો આગલો દિવસ).`)}</li>
        <li>${L('<b>When it opens:</b> only in the 2:30 and 3:25 runs, at most 5 new a day and 10 open. No new call in expiry week, near a result, in an F&O ban, or on a panic day.','<b>ક્યારે ખુલે:</b> ફક્ત 2:30 અને 3:25 ના રનમાં, રોજ વધુમાં વધુ 5 નવા અને 10 ચાલુ. એક્સપાયરી વીક, રિઝલ્ટ નજીક, F&O બેન કે પેનિકના દિવસે નવો કૉલ નહીં.')}</li>
        <li>${L('<b>How to judge it:</b> do not look only at the win %. One loss can take away the profit of one and a half wins or more, so look at the total and the biggest loss, after at least 30 closed calls.','<b>કેવી રીતે પારખવું:</b> ફક્ત જીત % ન જુઓ. એક હાર દોઢ કે વધુ જીતનો નફો ખાઈ શકે, એટલે ઓછામાં ઓછા 30 કૉલ પૂરા થાય પછી કુલ અને સૌથી મોટું નુકસાન જુઓ.')}</li>
        <li>${L('<b>Limit:</b> prices are checked only 8 times a day. If the price jumps between two checks, the exit is late and the loss can be bigger than the stop loss.','<b>મર્યાદા:</b> ભાવ દિવસમાં ફક્ત 8 વાર ચેક થાય છે. બે ચેક વચ્ચે ભાવ કૂદે તો એક્ઝિટ મોડી થાય અને નુકસાન સ્ટોપલોસ કરતાં મોટું થઈ શકે.')}</li></ol></details></section>
      ${b?`<section class="card"><h2 class="sec">${L('This rule on past data','જૂના ડેટા પર આ નિયમ')}</h2><div class="wrap"><table><thead><tr><th class="l">${L('Period','સમય')}</th><th>${L('Trades','ટ્રેડ')}</th><th>${L('Won','જીત')}</th><th>${L('Average','સરેરાશ')}</th><th>${L('Avg win','સરેરાશ જીત')}</th><th>${L('Avg loss','સરેરાશ હાર')}</th><th>${L('Worst','સૌથી ખરાબ')}</th><th>${L('Days held','દિવસ')}</th></tr></thead><tbody>${row('2022-24',b.old)}${row('2025-26',b.new)}${row(L('All','બધા'),b.all)}</tbody></table></div>
        <div class="note">${L('Average, win, loss and worst are % of the most the call could lose. Old option prices are not available, so premiums are estimated from IV: real results can be lower. The levels were chosen on 2022-24. The panic-day rule was added after seeing the big losses of April 2025 and April 2026, so 2025-26 looks a little better than it would have been live.','સરેરાશ, જીત, હાર અને સૌથી ખરાબ, બધું કૉલના વધુમાં વધુ નુકસાનના % માં છે. જૂના ઓપ્શનના ભાવ મળતા નથી, એટલે પ્રીમિયમ IV પરથી અંદાજ છે: ખરું પરિણામ ઓછું આવી શકે. લેવલ 2022-24 પરથી નક્કી કર્યા છે. પેનિક દિવસનો નિયમ એપ્રિલ 2025 અને એપ્રિલ 2026 ના મોટા નુકસાન જોયા પછી ઉમેર્યો છે, એટલે 2025-26 નું પરિણામ ખરેખર લાઇવમાં આવત તેના કરતાં થોડું સારું દેખાય છે.')}</div></section>`:''}`;
    const none=(id,t)=>$(id).innerHTML=`<tbody><tr><td class="mute" style="padding:12px 14px">${t}</td></tr></tbody>`;
    op.length?table($('pco'),openC,op,{sort:'t',dir:-1}):none('pco',L('No open call.','કોઈ કૉલ ચાલુ નથી.'));
    dn.length?table($('pcd'),doneC,dn,{sort:'xt',dir:-1}):none('pcd',L('No closed call yet.','હજુ કોઈ કૉલ પૂરો થયો નથી.'));
  }
  show(location.hash==='#paper'?'paper':'sig');
  const old=window.onNewData;window.onNewData=()=>{old&&old();if(pc.style.display!=='none')load().catch(()=>{})};
});
