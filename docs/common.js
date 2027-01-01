if(localStorage.navMini==='1')document.documentElement.classList.add('navmini');
// Shared helpers for all pages
// ---- language: English (default) / Gujarati. Static HTML: Gujarati text inside, English in data-en / data-en-ph / data-en-title
const LANG=localStorage.lang||'en';
const L=(en,gu)=>LANG==='en'?en:gu;
// outside text (NSE / BSE / news) is escaped before it goes into the page; links only http(s)
const escH=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const safeU=u=>/^https?:\/\//i.test(u||'')?escH(u):'#';
function applyLang(root=document){
  document.documentElement.lang=LANG;
  if(LANG!=='en')return;
  root.querySelectorAll('[data-en]').forEach(e=>e.innerHTML=e.dataset.en);
  root.querySelectorAll('[data-en-ph]').forEach(e=>e.placeholder=e.dataset.enPh);
  root.querySelectorAll('[data-en-title]').forEach(e=>e.title=e.dataset.enTitle);
}
// ---- layout: sidebar navigation + theme picker
(function(){
  const ICON={plan:'<rect x="4" y="4" width="16" height="17" rx="2"/><path d="M9 2v4M15 2v4M8 13l3 3 5-6"/>',index:'<path d="M3 17l5-6 4 4 7-9"/><path d="M3 21h18"/>',movement:'<path d="M6 4v16M12 7v10M18 3v18"/>',sector:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    results:'<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',scanner:'<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',signals:'<path d="M4 18l5-5 3 3 8-8"/><path d="M15 8h5v5"/>',
    alerts:'<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17v.5"/>',live:'<circle cx="12" cy="12" r="2"/><path d="M7.8 7.8a6 6 0 0 0 0 8.4M16.2 7.8a6 6 0 0 1 0 8.4M4.9 4.9a10 10 0 0 0 0 14.2M19.1 4.9a10 10 0 0 1 0 14.2"/>',
    sheets:'<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M4 9h16M4 15h16M10 3v18"/>',
    vsheet:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 4v16M13 9v11M18 9v11"/>',
    admin:'<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4.5-6 8-6s7 2 8 6"/>'};
  const NAMES={index:L('IV Dashboard','IV ડેશબોર્ડ'),plan:L('Today\'s Plan','આજનો પ્લાન'),movement:L('Movement','મૂવમેન્ટ'),sector:L('Sector Movement','સેક્ટર મૂવમેન્ટ'),results:L('Results','રિઝલ્ટ'),scanner:L('Option Scanner','ઓપ્શન સ્કેનર'),signals:L('IV Signals','IV સિગ્નલ'),alerts:L('Trap, News & Ban Alerts','ટ્રેપ, ન્યૂઝ અને બેન એલર્ટ'),live:L('Live News & Market Eye','લાઇવ ન્યૂઝ અને માર્કેટ આઈ'),sheets:L('Excel Sheets','એક્સેલ શીટ'),'vol-sheet':L('VOL Sheet','VOL શીટ'),'jodi-sheet':L('JODI Sheet','જોડી શીટ'),'move-sheet':L('Movement Sheet','મૂવમેન્ટ શીટ'),admin:L('Admin','એડમિન')};
  const page=(location.pathname.split('/').pop()||'index.html').replace('.html','')||'index';
  const side=document.createElement('aside');side.className='side';
  side.innerHTML='<div class="brand"><img src="logo.svg?v=5" alt="GSKK"><div>GSKK VolEdge<small>'+L('NSE F&amp;O volatility','NSE F&amp;O વોલેટિલિટી')+'</small></div></div>'+
    ['index','plan','live','alerts','movement','sector','results','scanner','signals','vol-sheet','jodi-sheet','move-sheet','sheets'].map(p=>`<a class="nl${p===page?' on':''}${p==='plan'?' pln" style="display:none':''}" href="${p}.html"><svg viewBox="0 0 24 24">${ICON[p]||ICON.vsheet}</svg>${NAMES[p]}</a>`).join('')+
    '<a class="nl adm" href="admin.html" style="display:none"><svg viewBox="0 0 24 24">'+ICON.admin+'</svg>'+NAMES.admin+'</a>'+
    '<div class="grow"></div><div class="foot"><div id="who"></div><button id="langBtn">'+L('ગુજરાતી માં જુઓ','View in English')+'</button><button id="themeBtn"></button></div>';
  document.body.prepend(side);document.body.classList.add('app');
  // « button / [ key: the menu folds to a thin icon strip so the page gets the whole width (remembered on every page)
  side.querySelectorAll('a.nl').forEach(a=>a.title=a.textContent.trim());
  const tog=document.createElement('button');tog.id='navTog';tog.title=L('Hide / show the menu names (key: [ )','મેનુના નામ છુપાવો / બતાવો (કી: [ )');
  const setMini=on=>{document.documentElement.classList.toggle('navmini',on);localStorage.navMini=on?'1':'0';tog.textContent=on?'»':'«'};
  tog.onclick=()=>setMini(!document.documentElement.classList.contains('navmini'));
  side.querySelector('.brand').append(tog);setMini(localStorage.navMini==='1');
  document.addEventListener('keydown',e=>{if(e.key==='['&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!(e.target.closest&&e.target.closest('input,textarea,select,[contenteditable]'))){e.preventDefault();tog.click()}});
  if(page==='admin')side.querySelector('.adm').style.display='flex',side.querySelector('.adm').classList.add('on');
  // option tools: IV vs movement, zigzag, straddle chart, strategy builder, option chain, OI buildup, FII / DII (listed just above Admin)
  const TOOLS=[['ivmove',L('IV vs Movement','IV સામે મૂવમેન્ટ'),'<path d="M5 20V8M10 20v-6M15 20V6M20 20v-9"/><path d="M3 10h18"/>'],
    ['zigzag',L('Zigzag Scanner','ઝિગઝેગ સ્કેનર'),'<path d="M3 16l4-8 4 8 4-8 4 8"/>'],
    ['straddle',L('Straddle Chart','સ્ટ્રેડલ ચાર્ટ'),'<path d="M3 12c2.5-7 5.5-7 9 0s6.5 7 9 0"/>'],
    ['strategy',L('Strategy Builder','સ્ટ્રેટેજી બિલ્ડર'),'<path d="M3 15h7l11-10"/><path d="M3 20h18"/>'],
    ['wizard',L('Strategy Wizard','સ્ટ્રેટેજી વિઝાર્ડ'),'<path d="M5 19L15 9M14 4v3M19 9h-3M17.5 5.5l-2 2"/>'],
    ['calc',L('Option Calculator','ઓપ્શન કેલ્ક્યુલેટર'),'<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 12h2M12 12h2M8 16h2M12 16h2M16 12v4"/>'],
    ['chain',L('Option Chain','ઓપ્શન ચેઇન'),'<path d="M4 6h16M4 12h16M4 18h16M12 3v18"/>'],
    ['oichange',L('OI Analysis','OI એનાલિસિસ'),'<path d="M4 20V12M8 20V7M12 20v-5M16 20V9M20 20v-3"/><path d="M3 4l5 3 4-2 5 3 4-2"/>'],
    ['screener',L('Options Screener','ઓપ્શન સ્ક્રીનર'),'<path d="M4 5h16l-6 7v6l-4 2v-8z"/>'],
    ['spikes',L('Spike Scanner','સ્પાઇક સ્કેનર'),'<path d="M13 3L5 14h6l-1 7 8-11h-6z"/>'],
    ['pulse',L('Market Pulse','માર્કેટ પલ્સ'),'<path d="M3 12h4l2-6 4 12 2-6h6"/>'],
    ['gex',L('GEX / VEX','GEX / VEX'),'<path d="M3 12h18M6 12V5M10 12V8M14 12v7M18 12v4"/>'],
    ['oi',L('OI Buildup','OI બિલ્ડઅપ'),'<path d="M5 20V10M10 20V4M15 20v-7M20 20v-11"/>'],
    ['fii',L('FII / DII Activity','FII / DII એક્ટિવિટી'),'<path d="M3 20h18M6 17v-6M10 17v-6M14 17v-6M18 17v-6M3 9l9-5 9 5z"/>']];
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',TOOLS.map(([p,n,ic])=>`<a class="nl${p===page?' on':''}" href="${p}.html"><svg viewBox="0 0 24 24">${ic}</svg>${n}</a>`).join(''));
  // Private pages (this one to W.D. Gann, and Today's Plan above): hidden until showPages finds the user's right to each
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl tpl${page==='planner'?' on':''}" href="planner.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 6h16" stroke-dasharray="3 3"/><path d="M4 12h16"/><path d="M4 18h16" stroke-dasharray="3 3"/><path d="M12 12V6M9.5 8.5L12 6l2.5 2.5"/></svg>${L('Trade Planner','ટ્રેડ પ્લાનર')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl trp${page==='trapcheck'?' on':''}" href="trapcheck.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M3 9h18" stroke-dasharray="3 3"/><path d="M3 18l6-5 4-8 3 8 5 5"/></svg>${L('Breakout Trap Check','બ્રેકઆઉટ ટ્રેપ ચેક')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl lst${page==='longshort'?' on':''}" href="longshort.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M7 20V5M3 9l4-4 4 4M17 4v15M13 15l4 4 4-4"/></svg>${L('Long-Short Trial','લોંગ-શોર્ટ ટ્રાયલ')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl dcy${page==='decay'?' on':''}" href="decay.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 4v16h16"/><path d="M7 6c2 8 6 10 13 11"/><path d="M16 14l4 3-4 2"/></svg>${L('Next Month Decay','નેક્સ્ટ મંથ ડીકે')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl bup${page==='updates'?' on':''}" href="updates.html" style="display:none"><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8 3v4M16 3v4M12 12.5v3M12 17.5v.1"/></svg>${L('Business Update Alert','બિઝનેસ અપડેટ એલર્ટ')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl scl${page==='calls'?' on':''}" href="calls.html" style="display:none"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>${L('Strategy Calls','સ્ટ્રેટેજી કૉલ')}</a>`);
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl tcy${page==='timecycle'?' on':''}" href="timecycle.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3"/><path d="M18 3v4h-4M6 21v-4h4M12 8v4l3 2"/></svg>${L('Time Cycle','ટાઇમ સાયકલ')}</a>`+
    `<a class="nl gan${page==='gann'?' on':''}" href="gann.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 4v16h16"/><path d="M4 20L20 4M4 20L12 4M4 20l16-8"/></svg>${L('W.D. Gann Levels','W.D. ગાન લેવલ')}</a>`+
    // same right as W.D. Gann Levels; its weekly table also needs the Time Cycle right
    `<a class="nl gan${page==='ganndates'?' on':''}" href="ganndates.html" style="display:none"><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8 3v4M16 3v4M8 17l3-3 2 2 3-3"/></svg>${L('F&O Cycle & Gann Dates','F&O સાયકલ અને ગાન તારીખ')}</a>`);
  // MCX live IV, Gann dates and time cycle: only the admin (my_pages never names it, and the storage rule has no page for its files)
  const mcxiv=page==='mcxiv',mcx=mcxiv||page==='mcx'||page==='timecycle'&&/[?&]mcx/.test(location.search);if(mcx)side.querySelector('.tcy').classList.remove('on');
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl mcx${mcxiv?' on':''}" href="mcxiv.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M3 17l5-6 4 4 7-9"/><path d="M3 21h18"/><circle cx="19" cy="6" r="2"/></svg>${L('MCX Live IV','MCX લાઇવ IV')}</a>`+
    `<a class="nl mcx${mcx&&!mcxiv?' on':''}" href="mcx.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M12 3c3.5 4.5 6 7.5 6 11a6 6 0 0 1-12 0c0-3.5 2.5-6.5 6-11z"/><path d="M12 11v4l2.5 1.5"/></svg>${L('MCX Cycle & Gann Dates','MCX સાયકલ અને ગાન તારીખ')}</a>`);
  // Company Desk: only the admin, like MCX
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl dsk${page==='desk'?' on':''}" href="desk.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M3 20h18M5 20V9l7-5 7 5v11"/><path d="M9 20v-6h6v6"/></svg>${L('Company Desk','કંપની ડેસ્ક')}</a>`);
  // Support / Resistance (MTF pivot engine): only the admin, like MCX
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl mtp${page==='mtf'?' on':''}" href="mtf.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M3 6h18M3 18h18" stroke-dasharray="3 3"/><path d="M4 15l4-6 4 5 4-6 4 4"/></svg>${L('Support / Resistance','સપોર્ટ / રેઝિસ્ટન્સ')}</a>`);
  // F&O History since 2008: private, with its own tick on the Admin page
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl his${page==='history'?' on':''}" href="history.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 5v14h16"/><path d="M7 15l3-5 3 3 6-8"/></svg>${L('F&O History 2008+','F&O હિસ્ટ્રી 2008+')}</a>`);
  // Ask AI: shown to members only while the admin has it switched on (addUserBar); the server checks again on every question
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl aia${page==='ask'?' on':''}" href="ask.html" style="display:none"><svg viewBox="0 0 24 24"><path d="M4 5h16v11H10l-5 4v-4H4z"/><path d="M12 7.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9z"/></svg>${L('Ask AI','AI ને પૂછો')}</a>`);
  // My Profile: account, subscription and login details of the logged-in user (just above Admin)
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl${page==='profile'?' on':''}" href="profile.html"><svg viewBox="0 0 24 24">${ICON.admin}</svg>${L('My Profile','મારી પ્રોફાઇલ')}</a>`);
  // Learn / how-to-use guide: menu link, plus a "? How to use" button on every page that opens its part of the guide
  side.querySelector('.adm').insertAdjacentHTML('beforebegin',`<a class="nl${page==='learn'?' on':''}" href="learn.html"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17v.5"/></svg>${L('Learn / How to use','શીખો / કેવી રીતે વાપરવું')}</a>`);
  const h=document.querySelector('header');
  if(h&&!mcx&&page!=='desk'&&page!=='learn'&&page!=='profile'){const t=h.querySelector('.tools')||h;t.insertAdjacentHTML('beforeend',`<a class="helpbtn" href="learn.html#${page.replace(/^(jodi|move)-sheet$/,'vol-sheet')}" title="${L('What this page shows and how to use it','આ પેજ શું બતાવે છે અને કેવી રીતે વાપરવું')}">? ${L('How to use','કેવી રીતે વાપરવું')}</a>`)}
  if(h){const b=document.createElement('button');b.className='menu';b.textContent='☰';b.onclick=()=>document.body.classList.toggle('navopen');h.prepend(b)}
  document.addEventListener('click',e=>{if(document.body.classList.contains('navopen')&&!e.target.closest('.side,.menu'))document.body.classList.remove('navopen')});
  // theme picker: classic light/dark plus four eye-comfort themes (colours live in common.css)
  const THEMES=[['light',L('Light','લાઇટ')],['dark',L('Dark','ડાર્ક')],['ivory','Ivory Gold'],['navy','Royal Navy'],['emerald','Emerald Graphite'],['ai','AI Terminal']];
  const tb=side.querySelector('#themeBtn'),ts=document.createElement('select');ts.id='themeSel';ts.title=L('Theme','થીમ');
  ts.innerHTML=THEMES.map(([k,n])=>`<option value="${k}">🎨  ${L('Theme','થીમ')}: ${n}</option>`).join('');tb.replaceWith(ts);
  const setT=t=>{if(!THEMES.some(x=>x[0]===t))t='light';document.documentElement.dataset.theme=t;localStorage.vt=t;ts.value=t};
  setT(localStorage.vt||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
  side.querySelector('#langBtn').onclick=()=>{localStorage.lang=LANG==='en'?'gu':'en';location.reload()};
  ts.onchange=()=>{setT(ts.value);if(window.onTheme)window.onTheme()};
})();
// ---- a member's own arrangement (menu pages, IV dashboard): shared helpers
// saved order first; an item added to the website later is not in it: it goes right after the one it follows in the normal order
function mergeOrd(DEF,saved){const o=[...new Set(saved||[])].filter(k=>DEF.includes(k));if(!o.length)return [...DEF];
  DEF.forEach((k,i)=>{if(!o.includes(k))o.splice(i?o.indexOf(DEF[i-1])+1:0,0,k)});return o}
// one text value kept in the member's own login account (user_metadata[field]), so it follows them to every device and never
// changes anyone else's view. This device keeps a copy (localStorage[lk]), so the page is right before the first paint.
function acctPref(field,lk,apply){let rev=0;
  const read=()=>{try{return JSON.parse(localStorage[lk]||'null')}catch(e){return null}};
  const keep=(u,o)=>{localStorage[lk]=JSON.stringify({u,o:o||'',t:Date.now()})};
  const uid=async()=>{if(!SB)return '';const {data:{session}}=await SB.auth.getSession();return session?session.user.id:''};
  // after login: another member's copy on this device is dropped; the account is asked again when the copy is older than 5 minutes
  async function sync(){const u=await uid(),c=read(),mine=c&&c.u===u;if(!mine&&c){localStorage.removeItem(lk);apply('')}
    if(!SB||mine&&Date.now()-c.t<5*6e4)return;
    const r=rev,{data,error}=await SB.auth.getUser();if(error||!data.user||data.user.id!==u||r!==rev)return;
    const o=(data.user.user_metadata||{})[field]||'';keep(u,o);apply(o)}
  async function save(o){rev++;const u=await uid();
    if(SB){const {error}=await SB.auth.updateUser({data:{[field]:o||null}});if(error)throw error}
    rev++;keep(u,o);apply(o)}
  return {read,sync,save}}
// drag a line of a list by its ⠿ with mouse or finger. box = the part that scrolls. The dragged line itself never leaves the page
// (its neighbours move around it), so a finger does not lose it
function dragRows(box){box.addEventListener('pointerdown',e=>{const g=e.target.closest('.grip');if(!g||e.button)return;e.preventDefault();
  const li=g.closest('li');let y=e.clientY,raf=0;li.classList.add('drag');g.setPointerCapture(e.pointerId);
  const step=()=>{const r=box.getBoundingClientRect();if(y<r.top+30)box.scrollTop-=8;else if(y>r.bottom-30)box.scrollTop+=8;
    const mid=x=>{const q=x.getBoundingClientRect();return q.top+q.height/2};let n;
    while((n=li.previousElementSibling)&&y<mid(n))li.after(n);
    while((n=li.nextElementSibling)&&y>mid(n))li.before(n);
    raf=requestAnimationFrame(step)};raf=requestAnimationFrame(step);
  const mv=ev=>{y=ev.clientY},up=()=>{cancelAnimationFrame(raf);li.classList.remove('drag');['pointermove','pointerup','pointercancel'].forEach((t,i)=>g.removeEventListener(t,i?up:mv))};
  g.addEventListener('pointermove',mv);g.addEventListener('pointerup',up);g.addEventListener('pointercancel',up)})}
// ---- menu order: every member arranges the pages of the menu in the order they like (button "Arrange pages" at the bottom of the
// menu, also on My Profile). Kept with acctPref (user_metadata.nav_order, localStorage.navOrd).
const NAVO=(function(){const side=document.querySelector('.side');
  const links=()=>[...side.querySelectorAll('a.nl')],key=a=>a.getAttribute('href').replace('.html','');
  const DEF=links().map(key);
  const full=v=>mergeOrd(DEF,typeof v==='string'?v.split(','):[]);
  const apply=v=>{const o=full(v);if(links().map(key).join()===o.join())return;
    const by=Object.fromEntries(links().map(a=>[key(a),a])),end=side.querySelector('.grow'),f=document.activeElement;
    o.forEach(k=>side.insertBefore(by[k],end));if(side.contains(f)&&f!==document.activeElement)f.focus({preventScroll:true});
    side.dispatchEvent(new Event('navorder'))};
  const {read,sync,save}=acctPref('nav_order','navOrd',apply);
  // the window: drag ⠿ with mouse or finger, or use the arrows. Only pages this member can see are listed.
  function open(){if(document.querySelector('dialog.navo'))return;document.body.classList.remove('navopen');
    const d=document.createElement('dialog');d.className='navo';
    const name=a=>[...a.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim();
    const seen=links().filter(a=>getComputedStyle(a).display!=='none'),by=Object.fromEntries(seen.map(a=>[key(a),a]));
    const btn=(c,t,s)=>`<button type="button" data-a="${c}" title="${t}" aria-label="${t}">${s}</button>`;
    d.innerHTML=`<h2>↕ ${L('Arrange pages','પેજ ગોઠવો')}</h2><p class="sub">${L('Drag a page by ⠿, or use the arrows. This changes only your own menu.','⠿ પકડીને પેજને ઉપર-નીચે ખેંચો, અથવા તીર વાપરો. ફક્ત તમારું મેનુ બદલાશે.')}</p><ol></ol><div class="err" role="alert"></div>
      <div class="acts"><button type="button" data-a="def">${L('Normal order','મૂળ ક્રમ')}</button><span></span><button type="button" data-a="x">${L('Cancel','રદ કરો')}</button><button type="button" data-a="ok" class="on">${L('Save','સેવ કરો')}</button></div>`;
    const ol=d.querySelector('ol'),err=d.querySelector('.err');
    const draw=ks=>{ol.innerHTML='';ks.forEach(k=>{const li=document.createElement('li');li.dataset.k=k;
      li.innerHTML='<span class="grip" aria-hidden="true">⠿</span>'+by[k].querySelector('svg').outerHTML+'<b></b>'+btn('top',L('Move to the top','સૌથી ઉપર લો'),'⤒')+btn('up',L('Move up','ઉપર લો'),'▲')+btn('dn',L('Move down','નીચે લો'),'▼');
      li.querySelector('b').textContent=name(by[k]);ol.append(li)})};
    draw(seen.map(key));
    d.onclick=async e=>{if(e.target===d){const r=d.getBoundingClientRect();
        if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();return}
      const b=e.target.closest('button');if(!b)return;const a=b.dataset.a,li=b.closest('li');
      if(a==='x')d.close();
      else if(a==='def')draw(DEF.filter(k=>by[k]));
      else if(a==='ok'){const ks=[...ol.children].map(x=>x.dataset.k);let i=0;
        // hidden pages keep their place, so a right given later does not disturb the order
        let o=links().map(key).map(k=>by[k]?ks[i++]:k);
        if(ks.join()===DEF.filter(k=>by[k]).join())o=[];
        b.disabled=true;err.textContent='';
        try{await save(o.join());d.close()}catch(x){b.disabled=false;err.textContent=L('Could not save. Check the internet and try again.','સેવ થયું નહીં. ઇન્ટરનેટ ચેક કરીને ફરી પ્રયત્ન કરો.')}}
      else if(li){if(a==='top')ol.prepend(li);else if(a==='up')li.previousElementSibling?.before(li);else li.nextElementSibling?.after(li);
        b.focus();li.scrollIntoView({block:'nearest'})}};
    dragRows(ol);
    d.addEventListener('keydown',e=>e.stopPropagation());   // page shortcuts ([ / M ?) stay off while it is open
    d.addEventListener('close',()=>d.remove());document.body.append(d);d.showModal()}
  const b=document.createElement('button');b.id='navOrdB';b.textContent='↕  '+L('Arrange pages','પેજ ગોઠવો');b.onclick=open;side.querySelector('#langBtn').before(b);
  const c=read();if(c)apply(c.o);
  return {open,sync}})();
applyLang();
// ---- small logo in the page title (shown on phones, where the sidebar is hidden); after applyLang so English text doesn't wipe it
document.querySelector('header h1')?.insertAdjacentHTML('afterbegin','<img class="mlogo" src="logo.svg?v=5" alt="GSKK">');
// ---- market open (9:15) and close (15:30) IST on trading days: Ganpati Bappa Morya flash for 1 second, once per event per day in each visible tab;
// 15:45, when stock options close: Har Har Mahadev with an animated picture, 3 seconds. The words are part of the picture, so a tab still running older code shows them too. Preview: ?bappa or ?bappa=mahadev
(function(){
  // NSE trading holidays on weekdays (YYYY-MM-DD). 2027: circular NSE/FAOP/78112. Add the next year here and in collector/nse_holidays.py
  const HOLIDAYS=['2026-12-25',...'01-26 03-10 03-22 03-26 04-14 04-15 04-19 05-17 06-16 10-29'.split(' ').map(x=>'2027-'+x)];
  const EV=[[9*60+15,L('Market open','માર્કેટ ખુલ્યું')],[15*60+30,L('Market close','માર્કેટ બંધ')],[15*60+45,L('Stock options close','સ્ટોક ઑપ્શન બંધ'),1]];
  function ist(){const d=new Date(Date.now()+(330+new Date().getTimezoneOffset())*60000);return{day:d.getDay(),min:d.getHours()*60+d.getMinutes(),ymd:d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')}}
  function show(lbl,hhm){const el=document.createElement('div');el.id='bappa';el.setAttribute('aria-live','polite');
    el.innerHTML=(hhm?'<div class="hh"><div class="hz"><img class="hhm" src="mahadev.webp?v=3" alt="હર હર મહાદેવ"><div class="hp"><i class="bolt"></i><i class="fire"></i><i class="ring"></i><i class="eye"></i>'+[8,20,33,47,60,71,82,93].map((x,i)=>'<i class="em" style="left:'+x+'%;animation-delay:'+(i*37%80)/100+'s"></i>').join('')+'</div></div></div>':'<img src="ganpati.webp?v=4" alt=""><b>ગણપતિ બાપ્પા મોરયા</b>')+'<small>'+lbl+'</small>';
    // wait for the picture (4 seconds at most), so a slow connection does not use up the time
    Promise.race([el.querySelector('img').decode().catch(()=>{}),new Promise(r=>setTimeout(r,4000))]).then(()=>{
      document.body.appendChild(el);setTimeout(()=>{el.classList.add('out');setTimeout(()=>el.remove(),250)},hhm?3200:1000)})}
  const seen={},get=(s,k)=>{try{return s.getItem(k)}catch{}},put=(s,k)=>{try{s.setItem(k,1)}catch{}};
  function tick(){const t=ist();if(t.day===0||t.day===6||HOLIDAYS.includes(t.ymd))return;
    // only in a tab that is on screen: a tab in the background must not use up the flash. In the first 2 minutes every such tab shows it once;
    // after that, up to 10 minutes, it shows on coming back to the site if no tab has shown it yet. Storage can be full or blocked: seen{} covers that
    if(document.hidden)return;
    for(const [m,lbl,hhm] of EV){const k='bappa'+t.ymd+m;if(t.min<m||t.min>=m+10||seen[k]||get(sessionStorage,k)||(t.min>=m+2&&get(localStorage,k)))continue;
      seen[k]=1;put(sessionStorage,k);put(localStorage,k);show(lbl,hhm)}}
  const pv=new URLSearchParams(location.search).get('bappa');
  if(pv!==null){const e=EV[pv==='mahadev'?2:0];setTimeout(()=>show(e[1],e[2]),1400)}
  setTimeout(tick,1400);setInterval(tick,15000);document.addEventListener('visibilitychange',tick);
})();
// ---- opening splash: logo shows briefly, then the site
if(document.documentElement.classList.contains('splash')){sessionStorage.sp=1;setTimeout(()=>{document.documentElement.classList.add('out');setTimeout(()=>document.documentElement.classList.remove('splash','out'),400)},900)}
const $=id=>document.getElementById(id);
// hover help for GEX and VEX: how to use them (same words on the IV dashboard and the GEX / VEX page)
const GXTIP={
  gex:L('How to use GEX:\n• Plus (+): price may stay in a range. Look here for option selling (straddle, strangle).\n• Minus (−): moves can be fast and big. Look here for option buying; sellers be careful.\n• Do not trust it around results, news or an F&O ban.\nEstimate only: check IVP and the chart too.',
    'GEX કેવી રીતે વાપરવું:\n• પ્લસ (+): ભાવ રેન્જમાં રહી શકે. ઓપ્શન વેચવા (સ્ટ્રેડલ, સ્ટ્રેંગલ) માટે સ્ક્રિપ્ટ અહીં શોધો.\n• માઇનસ (−): મૂવ ઝડપી અને મોટો થઈ શકે. ઓપ્શન ખરીદવા માટે જુઓ; વેચનાર સાવચેત રહે.\n• રિઝલ્ટ, ન્યૂઝ કે F&O બેન વખતે આના પર ભરોસો ન કરો.\nઆ ફક્ત અંદાજ છે: IVP અને ચાર્ટ પણ જુઓ.'),
  vex:L('How to use VEX:\n• Big number (+ or −): a change in IV matters more in this script.\n• Before a result: if IV rises, option buyers gain.\n• After a result: IV usually falls, so sellers gain and buyers lose.\nEstimate only: check IVP too, to see if IV is high or low.',
    'VEX કેવી રીતે વાપરવું:\n• મોટો આંકડો (+ કે −): આ સ્ક્રિપ્ટમાં IV બદલાય તેની અસર વધુ.\n• રિઝલ્ટ પહેલા: IV વધે તો ઓપ્શન ખરીદનારને ફાયદો.\n• રિઝલ્ટ પછી: IV સામાન્ય રીતે ઘટે, એટલે વેચનારને ફાયદો અને ખરીદનારને નુકસાન.\nઆ ફક્ત અંદાજ છે: IV ઊંચી છે કે નીચી તે IVP માં જુઓ.')};
const f=v=>v==null||v===''?'':(+v).toFixed(2).replace(/\.?0+$/,'');
const dmy=d=>d?d.slice(0,10).split('-').reverse().join('-'):'';
const sgn=v=>v==null?'':`<span class="${v>0?'up':v<0?'down':'mute'}">${v>0?'+':''}${f(v)}</span>`;
const safe=s=>s.replace(/[^A-Z0-9_-]/g,'_');
// ---- login gate (Supabase). Without config, data is read from the public folder.
const CFG=window.VOLEDGE||{};
// password-reset link: remember it before the Supabase client reads (and clears) the address bar
const URLH=location.hash+'&'+location.search;
let RECOVERY=/type=recovery/.test(URLH);
const LINKERR=/error_code=|error=/.test(URLH)?decodeURIComponent((URLH.match(/error_description=([^&]+)/)||[,''])[1].replace(/\+/g,' ')):'';
const SB=(CFG.SUPABASE_URL&&window.supabase)?window.supabase.createClient(CFG.SUPABASE_URL,CFG.SUPABASE_KEY):null;
let ACCESS=null;
// downloads (CSV / Excel) only for the admin and members the admin allows; storage rules enforce the Excel part too
// "Only IV dashboard download" tick (ACCESS.can_iv): opens just the button marked data-iv on index.html, no other file
let CANDL=!SB;
function dlUI(){const c=document.documentElement.classList;c.toggle('nodl',!CANDL);c.toggle('ivdl',!!ACCESS&&ACCESS.can_iv===true)}
(function(){const st=document.createElement('style');st.textContent='html.nodl button[id^="dl"]:not([data-iv]),html.nodl:not(.ivdl) button[data-iv],html.nodl #xl,html.nodl button[data-f],html.nodl .side a[href="sheets.html"]{display:none!important}';document.head.appendChild(st)})();
if(SB)document.documentElement.classList.add('nodl');
const ready=SB?gate():Promise.resolve();
ready.then(()=>NAVO.sync()).catch(()=>{});
// ---- data cache: a file already downloaded is reused on the next page or click instead of waiting for the network.
// It is reused while the data stamp (changed by every collector push) is the same; files sent on their own
// (news, live results, backtest, old sheets) and everything else are reused for 60 seconds at most without a check.
const DC={mem:new Map(),box:'gskk-data-1',fresh:60e3,solo:/^data\/(news|live_news|live_news_d|live_crit|live_eye|live_eye_d|live_q|live_vol|ban_live|fii|result_live|zigzag_bt|stamp|health)\.json|^data\/old\//};
function netText(u){
  if(!SB)return fetch(u+(u.includes('?')?'&':'?')+'v='+Date.now()).then(r=>{if(!r.ok)throw new Error(u);return r.text()});
  return SB.storage.from('data').download(u.replace(/^data\//,''),{cacheNonce:Date.now()}).then(({data,error})=>{if(error)throw error;return data.text()})}
const dcKey=u=>new URL('/__data_cache__/'+u,location.origin).href;
async function dcGet(u){try{if(!window.caches)return null;const r=await (await caches.open(DC.box)).match(dcKey(u));
  return r?{t:+r.headers.get('x-t')||0,s:r.headers.get('x-s')||'',text:await r.text()}:null}catch(e){return null}}
function dcPut(u,text,s){try{if(window.caches)caches.open(DC.box).then(c=>c.put(dcKey(u),new Response(text,{headers:{'content-type':'application/json','x-t':String(Date.now()),'x-s':s||''}}))).catch(()=>{})}catch(e){}}
function dcWipe(){try{window.caches&&caches.delete(DC.box)}catch(e){}Object.keys(localStorage).forEach(k=>{if(k.startsWith('gacc_'))localStorage.removeItem(k)});localStorage.removeItem('navOrd');localStorage.removeItem('ivOrd');sessionStorage.removeItem('dstamp');RIGHTS=null}
// the data stamp: checked at most every 30 seconds, shared by all pages of the tab
let _stamp=null;
function stampNow(){if(_stamp&&_stamp.v!=null&&Date.now()-_stamp.t<30e3)return _stamp.v;
  try{const ss=JSON.parse(sessionStorage.dstamp||'null');if(ss&&Date.now()-ss.t<30e3)return ss.v}catch(e){}return null}
function dataStamp(){if(_stamp&&Date.now()-_stamp.t<30e3)return _stamp.p;
  const known=stampNow(),st={t:Date.now(),v:known};
  st.p=known!=null?Promise.resolve(known):netText('data/stamp.json').then(t=>{const j=JSON.parse(t),v={s:String(j.stamp||''),f:j.f||{}};st.v=v;sessionStorage.dstamp=JSON.stringify({v,t:Date.now()});return v}).catch(()=>null);
  _stamp=st;return st.p}
function getText(u){const m=DC.mem.get(u);if(m&&Date.now()-m.t<20e3)return m.p;
  const p=(async()=>{const solo=DC.solo.test(u),c=await dcGet(u);
    // a saved copy is used when the data has not changed since it was saved: main files by their own
    // content hash (so the big results file is not fetched again every hour), the rest by the push stamp
    const tagOf=v=>{if(!v)return '';const h=v.f&&v.f[u.replace(/^data\//,'')];return h?'h'+h:v.s||''};
    // a copy younger than 60 s is used without a check, unless a newer data stamp is already known
    if(c&&Date.now()-c.t<DC.fresh){const k=solo?'':tagOf(stampNow());if(!k||c.s===k)return c.text}
    const sp=solo?Promise.resolve(null):dataStamp();
    let tag=solo?'':tagOf(stampNow());
    if(c&&!solo){const s=tagOf(await sp);if(s&&c.s===s)return c.text;tag=s}
    // the stamp is only written on a copy when it was known before the download began, so a copy is never marked newer than it is
    busy(1);try{const text=await netText(u);dcPut(u,text,tag||'');return text}finally{busy(-1)}})();
  p.catch(()=>DC.mem.delete(u));DC.mem.set(u,{p,t:Date.now()});return p}
async function getJSON(u){await ready;return JSON.parse(await getText(u))}
// live: when a new data run lands while a page is open, the new data is fetched quietly in the background.
// Pages that can update in place (window.onNewData, e.g. the IV dashboard) refresh their numbers without a
// reload, flicker or scroll jump; other pages keep what is on screen and show the new data on the next visit.
(function(){let seen=null;
  const pg=(location.pathname.split('/').pop()||'index.html').replace('.html','')||'index';
  const check=()=>{if(document.hidden)return;dataStamp().then(v=>{if(!v||!v.s)return;if(seen==null){seen=v.s;return}
    if(v.s===seen)return;seen=v.s;DC.mem.clear();
    if(typeof window.onNewData==='function'){try{window.onNewData()}catch(e){}}
    else (PREF[pg]||[]).forEach(f=>getText('data/'+f+'.json').catch(()=>{}))})};
  // every 2 min; in the minutes when a new IV slot lands (about 4 to 9 min after 9:30, 10:30 ...) every 20 s,
  // so the new IV shows quickly without extra downloads the rest of the day
  const SL=[570,630,690,720,750,810,870,925];let last=0;
  const soon=()=>{const d=new Date(Date.now()+(330+new Date().getTimezoneOffset())*6e4),m=d.getHours()*60+d.getMinutes();
    return d.getDay()>0&&d.getDay()<6&&SL.some(x=>m>=x+4&&m<=x+9)};
  const tick=()=>{const gap=soon()?19e3:119e3;if(Date.now()-last>=gap){last=Date.now();check()}};
  ready.then(()=>{setTimeout(()=>{last=Date.now();check()},5e3);setInterval(tick,20e3);document.addEventListener('visibilitychange',check)})})();
// the browser fetches a page in the background when its link is pointed at, so the click opens it at once
try{if(HTMLScriptElement.supports&&HTMLScriptElement.supports('speculationrules')){const sr=document.createElement('script');sr.type='speculationrules';
  sr.textContent=JSON.stringify({prefetch:[{where:{href_matches:'*.html'},eagerness:'moderate'}]});document.head.appendChild(sr)}}catch(e){}
// thin bar at the top while data is on its way, so a click always shows it was taken
let _busy=0,_busyT=0;
function busy(n){_busy+=n;let b=document.getElementById('ldbar');
  if(!b){b=document.createElement('div');b.id='ldbar';document.documentElement.appendChild(b)}
  clearTimeout(_busyT);if(_busy>0)_busyT=setTimeout(()=>b.classList.add('on'),120);else b.classList.remove('on');
  document.documentElement.classList.toggle('busy',_busy>0)}
// warm the cache for a page when its menu link is pointed at, so the page opens with its data already here
const PREF={index:['latest'],live:['news'],alerts:['news','traps'],movement:['movement'],sector:['sectors'],results:['results'],scanner:['scanner'],signals:['signals'],
  ivmove:['ivmove'],zigzag:['zigzag'],straddle:['latest'],strategy:['contracts','latest','scanner'],chain:['oi'],gex:['gex'],oi:['oi'],oichange:['oi'],calc:['contracts','latest','scanner'],wizard:['contracts','latest','scanner'],screener:['opt_screen','oi'],spikes:['live_vol','opt_spike'],pulse:['live_q','latest'],
  'vol-sheet':['grid/vol'],'jodi-sheet':['grid/jodi'],'move-sheet':['grid/move']};
(function(){const side=document.querySelector('.side');if(!side)return;let tm=0;
  const warm=a=>{const pg=(a.getAttribute('href')||'').replace('.html','');(PREF[pg]||[]).forEach(f=>ready.then(()=>getText('data/'+f+'.json')).catch(()=>{}))};
  side.addEventListener('pointerover',e=>{const a=e.target.closest('a.nl');clearTimeout(tm);if(a)tm=setTimeout(()=>warm(a),70)});
  side.addEventListener('touchstart',e=>{const a=e.target.closest('a.nl');if(a)warm(a)},{passive:true});
  side.addEventListener('focusin',e=>{const a=e.target.closest('a.nl');if(a)warm(a)})})();
// sign-up checks: Indian mobile (10 digits, starts 6-9) and no throw-away email services
const normMobile=v=>{v=String(v||'').replace(/[\s\-()]/g,'').replace(/^(\+?91|0)(?=\d{10}$)/,'');return /^[6-9]\d{9}$/.test(v)?v:''};
const BADMAIL=/(^|\.)(mailinator|yopmail|guerrillamail|sharklasers|10minutemail|tempmail|temp-mail|tempmailo|trashmail|getnada|maildrop|dispostable|fakeinbox|throwawaymail|mohmal|emailondeck|mintemail|mailnesia|spamgourmet|tempinbox|burnermail|moakt|tempr|discard|minuteinbox|example)\./i;
const gEsc=t=>String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
function gateUI(html){let el=document.getElementById('gate');
  if(!el){el=document.createElement('div');el.id='gate';document.body.appendChild(el)}
  el.innerHTML='<div class="gbox"><h2 style="display:flex;align-items:center;gap:10px"><img src="logo.svg?v=5" alt="" width="44" height="44">GSKK VolEdge</h2>'+html+'<div class="ownr" style="margin-top:14px"><i>'+L('Owner','માલિક')+'</i><b>KASHYAP KOTHLAWALA</b></div><div class="sub" style="text-align:center;margin-top:8px"><a href="#" id="gLang">'+L('ગુજરાતી માં જુઓ','View in English')+'</a></div></div>';
  el.querySelector('#gLang').onclick=e=>{e.preventDefault();localStorage.lang=LANG==='en'?'gu':'en';location.reload()};return el}
async function gate(){
  const st=document.createElement('style');st.textContent=`#gate{position:fixed;inset:0;background:var(--bg);z-index:50;display:flex;align-items:center;justify-content:center}
  .gbox{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;width:min(380px,92vw);display:grid;grid-template-columns:minmax(0,1fr);gap:10px;box-sizing:border-box}
  .gbox h2{margin:0 0 4px}.gbox input{width:100%;padding:10px 12px}.gbox .err{color:var(--down);font-size:13px;min-height:1em}
  .gtabs{display:grid;grid-template-columns:1fr 1fr;background:var(--soft);border:1px solid var(--line);border-radius:10px;padding:3px;gap:3px}
  .gtabs button{border:0;border-radius:8px;padding:8px;font-weight:700;background:none;color:var(--mute)}
  .gtabs button.on{background:var(--card);color:var(--acc);box-shadow:0 1px 3px rgba(0,0,0,.12)}
  .gform{display:grid;gap:10px}.gform #gGo{padding:10px;font-weight:700;font-size:15px}.gform #gGo:disabled{opacity:.7;cursor:wait}
  .gpw{position:relative}.gpw input{padding-right:44px}.gpw button{position:absolute;right:4px;top:50%;transform:translateY(-50%);border:0;background:none;padding:4px 8px;font-size:15px;opacity:.65}
  .gforgot{justify-self:end;font-size:13px;margin-top:-4px;text-decoration:none}.gforgot:hover,.gback:hover{text-decoration:underline}
  .gback{font-size:13px;text-decoration:none}.gtitle{font-weight:800;font-size:16px}
  .gmob{display:flex;align-items:stretch}.gmob span{display:flex;align-items:center;padding:0 10px;border:1px solid var(--line);border-right:0;border-radius:8px 0 0 8px;background:var(--soft);color:var(--mute);font-weight:600}
  .gmob input{border-radius:0 8px 8px 0;flex:1;min-width:0}.gok{color:var(--up,#16a34a);font-weight:600}`;document.head.appendChild(st);
  for(;;){
    const {data:{session}}=await SB.auth.getSession();
    if(session&&RECOVERY){await setNewPassword();RECOVERY=false;history.replaceState(null,'',location.pathname);continue}
    if(session){
      // access checked on an earlier page is reused for up to 6 hours, and confirmed with the server in the background
      const ck='gacc_'+session.user.id,today=new Date().toISOString().slice(0,10);let a=null;
      try{const c=JSON.parse(localStorage[ck]||'null');if(c&&Date.now()-c.t<6*36e5&&c.a&&c.a.ok&&(!c.a.expires_on||c.a.expires_on>=today))a=c.a}catch(e){}
      if(a){const was=JSON.stringify(a);SB.rpc('my_access').then(({data,error})=>{if(error)return;const b=data&&data[0];
          if(b&&b.ok){localStorage[ck]=JSON.stringify({t:Date.now(),a:b});if(JSON.stringify(b)!==was){ACCESS=b;RIGHTS=null;CANDL=b.plan==='admin'||b.can_dl===true;dlUI();addUserBar(b)}}
          else{localStorage.removeItem(ck);location.reload()}}).catch(()=>{})}
      else{const {data}=await SB.rpc('my_access');a=data&&data[0];if(a&&a.ok)localStorage[ck]=JSON.stringify({t:Date.now(),a});else localStorage.removeItem(ck)}
      ACCESS=a;
      if(a&&a.ok){document.getElementById('gate')?.remove();CANDL=a.plan==='admin'||a.can_dl===true;dlUI();addUserBar(a);return}
      await new Promise(res=>{const el=gateUI(`<div>${L('Logged in','લૉગિન')}: <b>${session.user.email}</b></div>
        <div>${a&&a.plan&&a.expires_on?L('Your plan ended on '+dmy(a.expires_on)+'.','તમારો પ્લાન '+dmy(a.expires_on)+' એ પૂરો થયો છે.'):L('You do not have access yet.','તમને હજુ ઍક્સેસ મળ્યો નથી.')}</div>
        <div class="sub">${L('Contact the admin for access','ઍક્સેસ માટે એડમિનનો સંપર્ક કરો')}${CFG.CONTACT?': '+CFG.CONTACT:''}. ${L('Refresh the page after you get access.','ઍક્સેસ મળ્યા પછી પેજ રિફ્રેશ કરો.')}</div>
        <button id="gRe">${L('Check again','ફરી ચેક કરો')}</button><button id="gOut">${L('Logout','લૉગઆઉટ')}</button>`);
        el.querySelector('#gRe').onclick=res;el.querySelector('#gOut').onclick=()=>{dcWipe();SB.auth.signOut().then(res)}});
      continue}
    await new Promise(res=>{let mode=(RECOVERY||LINKERR)?'reset':'in';
      // Log in / New account as two tabs on top, "Forgot password?" under the password box, Enter submits
      const draw=()=>{const tab=(m,t)=>`<button type="button" data-m="${m}" class="${mode===m?'on':''}">${t}</button>`;
        const el=gateUI(`${mode==='reset'?`<div class="gtitle">${L('Reset your password','પાસવર્ડ રીસેટ કરો')}</div><div class="sub">${L('Type your email. We will send you a link to set a new password.','તમારો ઈમેલ લખો. નવો પાસવર્ડ રાખવાની લિંક ઈમેલમાં આવશે.')}</div>`
            :`<div class="gtabs">${tab('in',L('Log in','લૉગિન'))}${tab('up',L('New account','નવું એકાઉન્ટ'))}</div>`}
        <form id="gF" class="gform" novalidate>
        ${mode==='up'?'<input id="gN" placeholder="'+L('Full name','પૂરું નામ')+'" autocomplete="name"><div class="gmob"><span>+91</span><input id="gM" type="tel" inputmode="numeric" maxlength="16" placeholder="'+L('Mobile number (10 digits)','મોબાઇલ નંબર (10 અંક)')+'" autocomplete="tel-national"></div>':''}
        <input id="gE" type="email" placeholder="${L('Email','ઈમેલ')}" autocomplete="email" required>
        ${mode!=='reset'?'<div class="gpw"><input id="gP" type="password" placeholder="'+L('Password (8+ characters)','પાસવર્ડ (8+ અક્ષર)')+'" autocomplete="'+(mode==='in'?'current':'new')+'-password"><button type="button" id="gEye" title="'+L('Show / hide password','પાસવર્ડ બતાવો / છુપાવો')+'">👁</button></div>':''}
        ${mode==='in'?'<a href="#" data-m="reset" class="gforgot">'+L('Forgot password?','પાસવર્ડ ભૂલી ગયા?')+'</a>':''}
        <button id="gGo" type="submit" class="on">${mode==='in'?L('Log in','લૉગિન'):mode==='up'?L('Create account','એકાઉન્ટ બનાવો'):L('Send reset link','રીસેટ લિંક મોકલો')}</button>
        </form><div class="err" id="gErr"></div>
        ${mode==='reset'?'<a href="#" data-m="in" class="gback">← '+L('Back to log in','લૉગિન પર પાછા')+'</a>':''}`);
        if(LINKERR&&mode==='reset'){el.querySelector('#gErr').textContent=L('This reset link has expired or was already used. Type your email below to get a fresh link, and open only the newest email.','આ રીસેટ લિંક જૂની થઈ ગઈ છે કે વપરાઈ ગઈ છે. નીચે ઈમેલ લખી નવી લિંક મંગાવો, અને ફક્ત સૌથી નવો ઈમેલ ખોલો.');history.replaceState(null,'',location.pathname)}
        el.querySelectorAll('[data-m]').forEach(a=>a.onclick=e=>{e.preventDefault();mode=a.dataset.m;draw()});
        const eye=el.querySelector('#gEye');if(eye)eye.onclick=()=>{const p=el.querySelector('#gP');p.type=p.type==='password'?'text':'password'};
        (el.querySelector('#gN')||el.querySelector('#gE')).focus();
        el.querySelector('#gF').onsubmit=async ev=>{ev.preventDefault();const go=el.querySelector('#gGo'),err=el.querySelector('#gErr');
          const email=el.querySelector('#gE').value.trim(),pw=el.querySelector('#gP')?.value;let r;
          if(!email){err.textContent=L('Type your email.','ઈમેલ લખો.');return}
          if(mode!=='reset'&&!pw){err.textContent=L('Type your password.','પાસવર્ડ લખો.');return}
          let name='',mobile='';
          if(mode==='up'){name=el.querySelector('#gN').value.trim().replace(/\s+/g,' ');mobile=normMobile(el.querySelector('#gM').value);
            if(name.length<3){err.textContent=L('Type your full name.','પૂરું નામ લખો.');return}
            if(!mobile){err.textContent=L('Type a valid 10-digit mobile number.','સાચો 10 અંકનો મોબાઇલ નંબર લખો.');return}
            if(!/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(email)||BADMAIL.test(email.split('@')[1])){err.textContent=L('Use your real email. Temporary / fake email addresses are not allowed.','તમારો સાચો ઈમેલ વાપરો. ટેમ્પરરી / ખોટા ઈમેલ ચાલશે નહીં.');return}
            if(pw.length<8){err.textContent=L('Password must be 8+ characters.','પાસવર્ડ 8+ અક્ષરનો રાખો.');return}}
          const t=go.textContent;go.disabled=true;go.textContent=L('Please wait…','રાહ જુઓ…');err.textContent='';
          try{
          if(mode==='in')r=await SB.auth.signInWithPassword({email,password:pw});
          else if(mode==='up')r=await SB.auth.signUp({email,password:pw,options:{data:{name,mobile},emailRedirectTo:location.origin+location.pathname}});
          else r=await SB.auth.resetPasswordForEmail(email,{redirectTo:location.origin+location.pathname});
          if(r.error){el.querySelector('#gErr').textContent=/rate limit|too many/i.test(r.error.message)?L('Too many emails were sent in the last hour. Please try again after some time. If it keeps happening, tell the admin.','છેલ્લા કલાકમાં ઘણા ઈમેલ મોકલાયા છે. થોડી વાર પછી ફરી પ્રયત્ન કરો. વારંવાર થાય તો એડમિનને જણાવો.'):/database error saving new user/i.test(r.error.message)?L('Check your name, mobile number and email.','નામ, મોબાઇલ નંબર અને ઈમેલ ચેક કરો.'):r.error.message;return}
          if(mode==='up'&&r.data.user&&Array.isArray(r.data.user.identities)&&!r.data.user.identities.length){err.textContent=L('An account with this email already exists. Log in, or use Forgot password.','આ ઈમેલથી એકાઉન્ટ પહેલેથી છે. લૉગિન કરો, કે Forgot password વાપરો.');return}
          if(mode==='reset'){el.querySelector('#gErr').textContent=L('Check your email.','ઈમેલ ચેક કરો.');return}
          if(mode==='up'&&!r.data.session){el.querySelector('#gErr').innerHTML='<span class="gok">'+L('Almost done. We sent a link to <b>'+gEsc(email)+'</b>. Open it to confirm your email, then log in.','લગભગ થઈ ગયું. <b>'+gEsc(email)+'</b> પર લિંક મોકલી છે. એ ખોલીને ઈમેલ કન્ફર્મ કરો, પછી લૉગિન કરો.')+'</span>';return}
          res()}finally{go.disabled=false;go.textContent=t}}};
      draw()});
  }}
function addUserBar(a){const w=document.getElementById('who');if(!w)return;
  const left=a.expires_on?Math.round((new Date(a.expires_on)-new Date())/864e5):null;
  w.innerHTML='<a href="profile.html" title="'+L('My Profile','મારી પ્રોફાઇલ')+'" style="display:block;color:var(--ink);font-weight:600;overflow:hidden;text-overflow:ellipsis;text-decoration:none">👤 '+a.email+'</a>'+a.plan.toUpperCase()+
    (a.expires_on?' · '+L('till ','')+dmy(a.expires_on)+L('',' સુધી')+(left!=null&&left<=5?' <b class="down">('+left+L(' days left',' દિવસ બાકી')+')</b>':''):'')+' · <a href="#" id="logout">'+L('Logout','લૉગઆઉટ')+'</a>';
  if(a.plan==='admin')document.querySelector('.side .adm').style.display='flex';
  pageRights(a).then(showPages);
  document.querySelector('.side .aia').style.display='flex';   // every member: words and tools are explained free (asktool.js); the AI itself has its own switch
  w.querySelector('#logout').onclick=e=>{e.preventDefault();dcWipe();SB.auth.signOut().then(()=>location.reload())}}
// Private pages: each has its own tick on the Admin page and its own link class here. The storage rule (setup.sql part 11)
// protects the data; this only shows the links. pageRights gives the keys of the pages this user may open.
const PAGE_LINK={calls:'scl',cycle:'tcy',gann:'gan',trap:'trp',plan:'pln',history:'his',longshort:'lst',decay:'dcy',updates:'bup',planner:'tpl',mcx:'mcx',desk:'dsk',mtf:'mtp'};
let RIGHTS=null;
function pageRights(a){return RIGHTS=RIGHTS||(async()=>{
  if(a.plan==='admin')return [...Object.keys(PAGE_LINK),'history_xl'];
  const {data,error}=await SB.rpc('my_pages');if(!error)return data||[];
  if(error.code!=='PGRST202')throw error;                    // no answer: not the same as no right (RIGHTS stays null)
  // part 11 not run yet: the older rights, each with its own function
  const has=fn=>SB.rpc(fn).then(r=>!r.error&&r.data===true),[c,p]=await Promise.all([has('can_see_cycle'),has('can_see_plan')]);
  return [a.can_calls===true&&'calls',c&&'cycle',p&&'plan'].filter(Boolean)})().catch(()=>{RIGHTS=null;return []})}
function showPages(list){for(const [k,cls] of Object.entries(PAGE_LINK)){const v=list.includes(k);
  document.querySelectorAll('.side .'+cls).forEach(e=>e.style.display=v?'flex':'none');document.documentElement.classList.toggle('may-'+cls,v)}}
if(!SB)showPages(['plan']);
// password reset link lands here: let the user set a new password
if(SB)SB.auth.onAuthStateChange(ev=>{if(ev==='PASSWORD_RECOVERY')RECOVERY=true});
// "Set a new password" screen, opened from the reset email link
function setNewPassword(){return new Promise(res=>{
  const el=gateUI(`<div class="gtitle">${L('Set a new password','નવો પાસવર્ડ રાખો')}</div>
    <form id="gF" class="gform" novalidate>
    <div class="gpw"><input id="gP" type="password" placeholder="${L('New password (8+ characters)','નવો પાસવર્ડ (8+ અક્ષર)')}" autocomplete="new-password"><button type="button" id="gEye" title="${L('Show / hide password','પાસવર્ડ બતાવો / છુપાવો')}">👁</button></div>
    <input id="gP2" type="password" placeholder="${L('Type it again','ફરી લખો')}" autocomplete="new-password">
    <button id="gGo" type="submit" class="on">${L('Save new password','નવો પાસવર્ડ સેવ કરો')}</button>
    </form><div class="err" id="gErr"></div>`);
  el.querySelector('#gEye').onclick=()=>{['#gP','#gP2'].forEach(i=>{const p=el.querySelector(i);p.type=p.type==='password'?'text':'password'})};
  el.querySelector('#gP').focus();
  el.querySelector('#gF').onsubmit=async ev=>{ev.preventDefault();const err=el.querySelector('#gErr'),go=el.querySelector('#gGo');
    const pw=el.querySelector('#gP').value,pw2=el.querySelector('#gP2').value;
    if(pw.length<8){err.textContent=L('Password must be 8+ characters.','પાસવર્ડ 8+ અક્ષરનો રાખો.');return}
    if(pw!==pw2){err.textContent=L('The two passwords are not the same.','બંને પાસવર્ડ સરખા નથી.');return}
    go.disabled=true;go.textContent=L('Please wait…','રાહ જુઓ…');err.textContent='';
    const {error}=await SB.auth.updateUser({password:pw});
    go.disabled=false;go.textContent=L('Save new password','નવો પાસવર્ડ સેવ કરો');
    if(error){err.textContent=/different from the old/i.test(error.message)?L('Choose a password different from the old one.','જૂના કરતાં અલગ પાસવર્ડ રાખો.'):error.message;return}
    err.innerHTML='<span class="gok">'+L('Password saved. Opening the website…','પાસવર્ડ સેવ થઈ ગયો. વેબસાઇટ ખુલે છે…')+'</span>';setTimeout(res,900)}})}
// site-wide risk strip: shown on every page when the market risk is "Caution" or higher
ready.then(()=>{if(location.pathname.endsWith('alerts.html'))return;
  getJSON('data/news.json').then(n=>{const r=n&&n.risk;if(!r||r.lvl<2)return;
    const m=document.querySelector('main');if(!m)return;const d=document.createElement('a');d.href='alerts.html';d.className='riskbar lv'+r.lvl;
    d.innerHTML='<b>⚠ '+(LANG==='en'?r.label[0]:r.label[1])+' ('+r.score+'/100)</b> · '+r.why.slice(0,2).map(w=>LANG==='en'?w[0]:w[1]).join(' · ')+' <u>'+L('See alerts','એલર્ટ જુઓ')+' →</u>';
    m.prepend(d)}).catch(()=>{})});
function saveCSV(name,rows){if(!CANDL){alert(L('Downloads are only for the admin.','ડાઉનલોડ ફક્ત એડમિન માટે છે.'));return}
  const t=rows.map(r=>r.map(v=>v==null?'':(''+v).includes(',')?`"${v}"`:v).join(',')).join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t],{type:'text/csv'}));a.download=name;a.click()}
// sortable table: cols=[[key,label,renderFn?,cls?]], rows=array of objects
// segments.csv (public file): symbol → {g: segment, o: order (peers side by side), b: business group}.
// One list for the IV dashboard and the VOL / Movement / Jodi sheets, so they always group the same way.
let _seg=null;
function segMap(){return _seg??=fetch('segments.csv?v='+Date.now()).then(r=>r.ok?r.text():'').catch(()=>'').then(t=>{const m={};
  t.trim().split('\n').slice(1).forEach(l=>{const [s,g,o,b]=l.trim().split(',');if(s&&g)m[s]={g,o:+o,b:b||''}});return m})}
// add the rest of a long table in small steps; a newer draw of the same table stops the older one
function moreRows(el,rest,row,done,per=400){const tok=el._rowTok=(el._rowTok||0)+1,tb=el.tBodies[0];let i=0;
  const step=()=>{if(el._rowTok!==tok)return;const end=Math.min(rest.length,i+per);let h='';for(;i<end;i++)h+=row(rest[i]);
    if(h)tb.insertAdjacentHTML('beforeend',h);if(i<rest.length)setTimeout(step,0);else if(done)done()};
  if(rest.length)setTimeout(step,0);else if(done)done()}
function table(el,cols,rows,opts={}){
  let key=opts.sort||cols[0][0],dir=opts.dir||1;
  const draw=()=>{
    const list=[...rows].sort((a,b)=>{const x=a[key],y=b[key];
      if(x==null||x==='')return 1;if(y==null||y==='')return -1;return (x>y?1:x<y?-1:0)*dir});
    const row=r=>`<tr data-s="${r.s||''}">`+cols.map(([k,,fn,c])=>`<td class="${c||''}">${fn?fn(r[k],r):r[k]??''}</td>`).join('')+'</tr>';
    // a long list shows its first rows at once and adds the rest right after, so the click answers without a pause
    const first=list.length>400?250:list.length;
    // opts.groups = [[label, number of columns, class], ...]: a band of group names above the column names
    const tg=opts.groups?'<tr class="tg">'+opts.groups.map(([l,n,c])=>`<th colspan="${n}" class="${c||''}">${l}</th>`).join('')+'</tr>':'';
    el.innerHTML='<thead>'+tg+'<tr>'+cols.map(([k,l,,c,tip])=>`<th data-k="${k}" class="${c||''}${k===key?' sorted '+(dir>0?'asc':'desc'):''}"${tip?` title="${tip}" style="cursor:help"`:''}>${l}${tip?' <span class="mute" style="font-size:10px">ⓘ</span>':''}</th>`).join('')+'</tr></thead><tbody>'+
      list.slice(0,first).map(row).join('')+'</tbody>';
    moreRows(el,list.slice(first),row);
  };
  el.onclick=e=>{const th=e.target.closest('th');if(th){const k=th.dataset.k;if(!k)return;dir=key===k?-dir:-1;key=k;draw();return}
    const tr=e.target.closest('tbody tr');if(tr&&opts.click)opts.click(tr.dataset.s)};
  draw();return {set(r){rows=r;draw()}};
}
// tiny bar chart (SVG) for {label:value}
function bars(svg,obj,opts={}){
  const ks=Object.keys(obj);if(!ks.length){svg.style.height='30px';svg.innerHTML='<text x="10" y="20" font-size="12" fill="gray">'+L('Not enough data yet','હજુ ડેટા ઓછો છે')+'</text>';return}
  const W=svg.clientWidth||400,H=opts.h||160,PL=46,B=18,T=8,vals=ks.map(k=>obj[k]);
  const up=Math.max(0,...vals),dn=Math.max(0,...vals.map(v=>-v)),tot=(up+dn)||0.01,bw=(W-PL-4)/ks.length,y0=T+(H-T-B)*up/tot;
  let g=`<line x1="${PL}" x2="${W}" y1="${y0}" y2="${y0}" stroke="gray" stroke-width=".5"/>`;
  const u=opts.unit||'';
  ks.forEach((k,i)=>{const v=obj[k],h=Math.abs(v)/tot*(H-T-B),x=PL+i*bw+1;
    g+=`<rect x="${x}" y="${v>=0?y0-h:y0}" width="${Math.max(1,bw-2)}" height="${h}" fill="${v>=0?'var(--up)':'var(--down)'}"><title>${opts.lab?k.split('-').reverse().join('-'):k}: ${f(Math.abs(v))}${u}${opts.greenUp?(v>=0?L(' (price up)',' (ભાવ વધ્યો)'):L(' (price down)',' (ભાવ ઘટ્યો)')):''}</title></rect>`;
    const step=Math.ceil(ks.length/16);if(i%step==0)g+=`<text x="${x+bw/2}" y="${H-4}" font-size="10" text-anchor="middle" fill="gray">${opts.lab?opts.lab(k):k}</text>`});
  g+=(up?`<text x="${PL-4}" y="${T+8}" font-size="10" text-anchor="end" fill="gray">▲${up.toFixed(1)}${u}</text>`:'')+`<text x="${PL-4}" y="${y0+3}" font-size="10" text-anchor="end" fill="gray">0</text>`+(dn?`<text x="${PL-4}" y="${H-B}" font-size="10" text-anchor="end" fill="gray">▼${dn.toFixed(1)}${u}</text>`:'');
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.style.height=H+'px';svg.innerHTML=g;
}

// Wide tables: let a mouse drag the table left/right (normal wheel only scrolls up/down),
// and treat a drag as a pan, not a row click.
(function(){let w=null,x0=0,y0=0,sl=0,st=0,moved=false;
  document.addEventListener('mousedown',e=>{if(e.button!==0||e.target.closest('input,select,button,a,textarea'))return;
    const el=e.target.closest('.wrap');if(!el||el.scrollWidth<=el.clientWidth+2)return;
    w=el;x0=e.clientX;y0=e.clientY;sl=el.scrollLeft;st=el.scrollTop;moved=false});
  addEventListener('mousemove',e=>{if(!w)return;const dx=e.clientX-x0,dy=e.clientY-y0;
    if(!moved&&Math.abs(dx)+Math.abs(dy)<6)return;
    if(!moved){moved=true;w.classList.add('drag')}
    w.scrollLeft=sl-dx;w.scrollTop=st-dy;e.preventDefault()});
  addEventListener('mouseup',()=>{if(!w)return;w.classList.remove('drag');
    if(moved)addEventListener('click',ev=>{ev.stopPropagation();ev.preventDefault()},{capture:true,once:true});
    w=null});
})();
// ---- alerts: every alert of the site (results, critical news, news flash, ban exit, next-month IV) goes into one small panel at
// the bottom right. A new alert opens it for 10 seconds, then it folds by itself into the 🔔 button, which keeps the unread count,
// so nothing has to be clicked and nothing is missed. One click on ✕ (or Esc) marks everything seen. The list is kept on this device, so an
// alert that was shown once does not open again on the next page.
// NTF.put({id, ic, c, t, b, go, quiet}): id = same id replaces the old one; c = up / down / warn (colour); t / b = title and text (safe HTML);
// go = page to open, or the name of a handler in NTF.on; quiet = only update the text, do not open the panel or count it as new
const NTF=(function(){const KEY='ntf',SHOW=10e3,KEEP=36*36e5;let timer=0,opened='',hover=false;const on={};
  const load=()=>{try{return JSON.parse(localStorage[KEY]||'[]').filter(x=>Date.now()-x.at<KEEP)}catch(e){return []}};
  const store=l=>{try{localStorage[KEY]=JSON.stringify(l.slice(0,60))}catch(e){}};
  const hm=at=>new Date(at).toLocaleTimeString('en-GB',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'});
  let btn=null,box=null;
  function build(){if(btn)return;
    btn=document.createElement('button');btn.id='ntfBtn';btn.type='button';btn.title=L('Alerts: click to see them all','એલર્ટ: બધા જોવા ક્લિક કરો');
    box=document.createElement('div');box.id='ntf';box.setAttribute('role','status');document.body.append(btn,box);
    btn.onclick=()=>show('all');
    // the timer waits while the mouse is on the panel, so it never folds while it is being read
    box.onpointerenter=()=>hover=true;box.onpointerleave=()=>hover=false;
    box.onclick=e=>{if(e.target.closest('.nx')){seenAll();return}
      if(e.target.closest('a'))return;const r=e.target.closest('.ni');if(!r)return;
      const l=load(),x=l.find(i=>i.id===r.dataset.id);if(!x)return;x.r=1;store(l);fold();
      if(on[x.go])on[x.go]();else if(x.go)location.href=x.go}}
  function draw(){if(!btn)return;const l=load(),n=l.filter(x=>!x.r).length;
    btn.innerHTML='🔔'+(n?`<b>${n}</b>`:'');btn.classList.toggle('un',n>0);btn.style.display=l.length&&!opened?'':'none';
    box.classList.toggle('open',!!opened);if(!opened)return;
    const v=opened==='all'?l:l.filter(x=>!x.r);
    box.innerHTML=`<div class="nh"><b>🔔 ${L('Alerts','એલર્ટ')}${n?' ('+n+')':''}</b><button type="button" class="nx" title="${L('Mark all seen and close (Esc)','બધા જોયા, બંધ કરો (Esc)')}">${n?L('All seen','બધું જોયું')+' ':''}✕</button></div><div class="nl2">`+
      v.map(x=>`<div class="ni ${x.c||''}${x.r?' rd':''}" data-id="${gEsc(x.id)}"><i>${x.ic}</i><div><div class="nt"><span>${x.t}</span><small>${hm(x.at)}</small></div>${x.b?`<div class="nb">${x.b}</div>`:''}</div></div>`).join('')+'</div>'}
  function fold(){opened='';hover=false;clearTimeout(timer);draw()}
  function seenAll(){store(load().map(x=>({...x,r:1})));fold()}
  function show(how){opened=how;clearTimeout(timer);draw();
    if(how==='new'){const end=()=>{if(document.hidden||hover){timer=setTimeout(end,2e3);return}fold()};timer=setTimeout(end,SHOW)}}
  ready.then(()=>{build();draw()});
  // Esc = the ✕ button. A big pop-up or the shortcuts list on top closes first, the next Esc closes this panel
  document.addEventListener('keydown',e=>{if(e.key!=='Escape'||!opened||e.defaultPrevented||document.querySelector('.kbhelp'))return;e.preventDefault();seenAll()});
  addEventListener('storage',e=>{if(e.key!==KEY)return;if(opened==='new'&&!load().some(x=>!x.r))fold();else draw()});   // seen in one tab = seen in the others
  return {on,put(x){const l=load(),old=l.find(i=>i.id===x.id);
    if(x.quiet){if(!old)return;Object.assign(old,{t:x.t,b:x.b});store(l);draw();return}
    store([{id:x.id,ic:x.ic,c:x.c,t:x.t,b:x.b,go:x.go,at:Date.now()},...l.filter(i=>i.id!==x.id)]);
    ready.then(()=>{build();if(opened==='all')draw();else show('new')})}}})();

// ---- live results (NSE + BSE, checked every 10 minutes in result season): alert on every page for new results / result dates
const RL_SEEN='rlSeen';
function rlText(it){const src=it.src.join(' + ');
  if(it.k==='date')return {t:`${escH(it.s)} · ${L('result date','રિઝલ્ટ તારીખ')} ${dmy(it.rd)}`,b:src};
  const links=Object.entries(it.url||{}).filter(([,u])=>u).map(([s,u])=>`<a href="${safeU(u)}" target="_blank" rel="noopener">${escH(s)} PDF</a>`).join(' · ');
  return {t:`${escH(it.s)} · ${L('result announced','રિઝલ્ટ આવ્યું')}`,b:`${links?links+' · ':''}${src} ${dmy(it.t.slice(0,10))} ${it.t.slice(11)} · ${escH((it.head||'').slice(0,110))}`}}
function rlShow(d){if(!d||!d.items)return;
  const now=Date.now(),seen=new Set(JSON.parse(localStorage[RL_SEEN]||'[]'));
  const recent=d.items.filter(it=>now-new Date(it.t.replace(' ','T')+':00+05:30')<36*36e5);
  const nav=document.querySelector('.side a[href="results.html"]');
  if(nav){nav.querySelector('.rlb')?.remove();const n=recent.filter(it=>it.k==='result').length;if(n)nav.insertAdjacentHTML('beforeend',`<span class="rlb" title="${L('Results announced in the last 36 hours','છેલ્લા 36 કલાકમાં આવેલા રિઝલ્ટ')}">${n}</span>`)}
  const fresh=recent.filter(it=>!seen.has(it.id));if(!fresh.length)return;
  // many at once (first visit of the day in result season): one line with all the names
  if(fresh.length>3){const nm=k=>[...new Set(fresh.filter(it=>it.k===k).map(it=>escH(it.s)))],r=nm('result'),t=nm('date');
    NTF.put({id:'rl'+fresh[0].id,ic:'📊',c:'warn',go:'results.html#live',t:L('New on NSE / BSE','NSE / BSE પર નવું')+' ('+fresh.length+')',
      b:[r.length&&L('Results','રિઝલ્ટ')+': <b>'+r.join(', ')+'</b>',t.length&&L('Result dates','રિઝલ્ટ તારીખ')+': <b>'+t.join(', ')+'</b>'].filter(Boolean).join('<br>')})}
  else fresh.forEach(it=>NTF.put({id:'rl'+it.id,ic:it.k==='date'?'📅':'📊',c:'warn',go:'results.html#live',...rlText(it)}));
  d.items.forEach(it=>seen.add(it.id));localStorage[RL_SEEN]=JSON.stringify([...seen].slice(-1500))}
function rlPoll(){if(document.hidden)return;getJSON('data/result_live.json').then(d=>{window.RLIVE=d;rlShow(d);if(window.onLive)window.onLive(d)}).catch(()=>{})}
ready.then(()=>{rlPoll();setInterval(rlPoll,3*60e3);document.addEventListener('visibilitychange',()=>{if(!document.hidden)rlPoll()})});

// ---- keyboard: arrow keys in the sidebar menu, and page shortcuts (Alt+1..9, Alt+0, Alt+↑/↓, /, ?, M)
(function(){const side=document.querySelector('.side');if(!side)return;
  const links=()=>[...side.querySelectorAll('a.nl')].filter(a=>a.offsetParent!==null||getComputedStyle(a).display!=='none');
  const KEYS=['1','2','3','4','5','6','7','8','9','0'];
  const mark=()=>links().forEach((a,i)=>{let k=a.querySelector('kbd');if(i>=KEYS.length){if(k)k.remove();return}
    if(!k){k=document.createElement('kbd');a.append(k)}k.textContent=KEYS[i];k.title='Alt+'+KEYS[i]});
  mark();setTimeout(mark,1500);// Admin link can appear after login
  side.addEventListener('navorder',mark);
  const typing=e=>e.target.closest&&e.target.closest('input,textarea,select,[contenteditable=""],[contenteditable=true]');
  const go=a=>{if(a)location.href=a.getAttribute('href')};
  const cur=()=>{const l=links();return Math.max(0,l.findIndex(a=>a.classList.contains('on')))};
  // menu: ↑ ↓ go through every item in the sidebar (pages, Admin, logout, language, theme, shortcuts).
  // Tab never moves inside the menu: it jumps to the page on the right.
  const items=()=>[...side.querySelectorAll('a[href],button,select')].filter(x=>x.offsetParent!==null&&!x.disabled);
  side.addEventListener('keydown',e=>{const a=e.target.closest('a[href],button,select');if(!a||e.altKey||e.ctrlKey||e.metaKey)return;
    if(e.key==='Tab'){e.preventDefault();if(!e.shiftKey){const z=zone();if(z)focusZone(z)}return}
    const l=items(),i=l.indexOf(a);if(i<0)return;let j=-1;
    if(e.key==='ArrowDown')j=(i+1)%l.length;else if(e.key==='ArrowUp')j=(i-1+l.length)%l.length;
    else if(e.key==='Home')j=0;else if(e.key==='End')j=l.length-1;
    else if(e.key===' '&&a.matches('a')){e.preventDefault();go(a);return}
    if(j>=0){e.preventDefault();l[j].focus()}});
  // page area: Tab from the menu lands here. ↑ ↓ move through table rows (Enter opens the row),
  // or scroll the page when it has no table. Shift+Tab goes back to the menu.
  const rowsOf=w=>[...w.querySelectorAll('tbody tr')].filter(r=>r.offsetParent!==null);
  const zones=()=>[...document.querySelectorAll('main .wrap')].filter(w=>w.offsetParent!==null&&rowsOf(w).length);
  const zone=()=>zones()[0]||document.querySelector('main');
  function focusZone(z){if(!z.hasAttribute('tabindex'))z.tabIndex=z.matches('.wrap')?0:-1;z.focus({preventScroll:false});
    if(z.matches('.wrap')&&!z.querySelector('tr.kbsel'))pick(z,0)}
  function pick(w,i){const r=rowsOf(w);if(!r.length)return;i=Math.max(0,Math.min(r.length-1,i));
    w.querySelectorAll('tr.kbsel').forEach(x=>x.classList.remove('kbsel'));r[i].classList.add('kbsel');r[i].scrollIntoView({block:'nearest'})}
  zones().forEach(w=>w.tabIndex=0);setTimeout(()=>zones().forEach(w=>{if(!w.hasAttribute('tabindex'))w.tabIndex=0}),1500);
  document.addEventListener('focusin',e=>{const w=e.target;if(w.matches&&w.matches('main .wrap')&&w.matches(':focus-visible')&&!w.querySelector('tr.kbsel'))pick(w,0)});
  document.addEventListener('keydown',e=>{const z=e.target;if(!z.matches||!z.matches('main .wrap, main')||e.altKey||e.ctrlKey||e.metaKey)return;
    if(e.key==='Tab'&&e.shiftKey){e.preventDefault();const l=links();(l[cur()]||l[0]).focus();return}
    if(!z.matches('.wrap'))return;const r=rowsOf(z);if(!r.length)return;
    const i=Math.max(0,r.findIndex(x=>x.classList.contains('kbsel'))),step=Math.max(1,Math.floor(z.clientHeight/40));
    const to={ArrowDown:i+1,ArrowUp:i-1,PageDown:i+step,PageUp:i-step,Home:0,End:r.length-1}[e.key];
    if(to!==undefined){e.preventDefault();pick(z,to);return}
    if(e.key==='Enter'||e.key===' '){const t=r.find(x=>x.classList.contains('kbsel'));if(t){e.preventDefault();(t.querySelector('td')||t).click()}}});
  // so ↓ ↑ work in the menu right after a page opens (unless the page already put the cursor somewhere)
  if(innerWidth>860)setTimeout(()=>{if(document.activeElement===document.body){const l=links();(l[cur()]||l[0]).focus({preventScroll:true})}},0);
  let help=null,clicked=false;addEventListener('mousedown',e=>{if(!e.target.closest('.side'))clicked=true},true);
  function showHelp(){if(help){help.remove();help=null;return}
    const l=links();help=document.createElement('div');help.className='kbhelp';
    const row=(k,t)=>`<tr><td>${k.split(' ').map(x=>'<kbd>'+x+'</kbd>').join(' ')}</td><td>${t}</td></tr>`;
    help.innerHTML=`<div class="card"><div class="row" style="padding:12px 16px 4px"><h2 style="margin:0;font-size:16px">⌨ ${L('Keyboard shortcuts','કીબોર્ડ શોર્ટકટ')}</h2><button class="x">✕</button></div><table>`+
      l.slice(0,KEYS.length).map((a,i)=>row('Alt '+KEYS[i],a.textContent.replace(/\d$/,''))).join('')+
      row('Alt ↓',L('Next page','આગલું પેજ'))+row('Alt ↑',L('Previous page','પાછલું પેજ'))+
      row('[',L('Fold the menu to icons / open it again (more room for the page)','મેનુને ફક્ત આઇકન બનાવો / ફરી ખોલો (પેજ માટે વધુ જગ્યા)'))+row('M',L('Go to the menu, then ↑ ↓ to move and Enter to open','મેનુ પર જાઓ, પછી ↑ ↓ થી ફરો અને Enter થી ખોલો'))+row('Tab',L('From the menu, go into the page: ↑ ↓ move through table rows, Enter opens','મેનુમાંથી પેજમાં જાઓ: ↑ ↓ થી ટેબલની લાઇનમાં ફરો, Enter થી ખોલો'))+row('Shift Tab',L('Back to the menu','પાછા મેનુમાં'))+
      row('/',L('Search script','સ્ક્રિપ્ટ શોધો'))+row('?',L('Show / hide this list','આ લિસ્ટ બતાવો / છુપાવો'))+row('Esc',L('Close','બંધ કરો'))+'</table></div>';
    help.onclick=e=>{if(e.target===help||e.target.closest('.x'))showHelp()};document.body.append(help)}
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&help){showHelp();return}
    if(e.altKey&&!e.ctrlKey&&!e.metaKey){const d=e.code.startsWith('Digit')?e.code.slice(5):e.code.startsWith('Numpad')?e.code.slice(6):'';
      const l=links();
      if(KEYS.includes(d)){const a=l[KEYS.indexOf(d)];if(a){e.preventDefault();go(a)}return}
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();go(l[(cur()+(e.key==='ArrowDown'?1:l.length-1))%l.length])}
      return}
    if(e.ctrlKey||e.metaKey||typing(e))return;
    if((e.key==='ArrowDown'||e.key==='ArrowUp')&&document.activeElement===document.body&&!clicked&&!e.shiftKey&&innerWidth>860){
      e.preventDefault();const l=links(),i=cur();(l[(i+(e.key==='ArrowDown'?1:l.length-1))%l.length]).focus();return}
    if(e.key==='?'){e.preventDefault();showHelp()}
    else if(e.key==='/'){const q=document.getElementById('q');if(q){e.preventDefault();q.focus();q.select()}}
    else if(e.key==='m'||e.key==='M'){e.preventDefault();if(innerWidth<=860)document.body.classList.add('navopen');const l=links();(l[cur()]||l[0]).focus()}});
  const foot=side.querySelector('.foot');
  if(foot){const b=document.createElement('button');b.textContent='⌨  '+L('Shortcuts','શોર્ટકટ')+'  (?)';b.onclick=showHelp;foot.append(b)}
  if(foot){const o=document.createElement('div');o.className='ownr';o.innerHTML='<i>'+L('Owner','માલિક')+'</i><b>KASHYAP KOTHLAWALA</b>';foot.append(o)}
})();
// ---- F&O ban tag: a small "BAN" next to every script in today's NSE ban list, on every page.
// Uses the ban list saved by fetch_news.py (data/news.json), so the tag goes away by itself when a script leaves the ban.
(function(){let BAN=new Set(),pend=0;
  const st=document.createElement('style');
  st.textContent='.bantag{display:inline-block;margin-left:5px;padding:0 4px;border-radius:4px;font-size:9.5px;font-weight:800;line-height:14px;vertical-align:middle;letter-spacing:.3px;color:#fff;background:var(--down)}';
  document.head.appendChild(st);
  const tip=L('In F&O ban period: no new positions, IV and premiums are not normal','F&O બેન પિરિયડમાં: નવી પોઝિશન નહીં, IV અને પ્રીમિયમ સામાન્ય નથી');
  function mark(){pend=0;
    document.querySelectorAll('.bantag').forEach(t=>{const h=t.closest('[data-s]');if(!h||!BAN.has(h.dataset.s))t.remove()});
    if(!BAN.size)return;
    document.querySelectorAll('[data-s]').forEach(el=>{const s=el.dataset.s;if(!s||!BAN.has(s))return;
      const host=el.tagName==='TR'?el.cells[0]:el;if(!host||host.querySelector('.bantag'))return;
      const t=document.createElement('span');t.className='bantag';t.textContent='BAN';t.title=tip;host.appendChild(t)})}
  const later=()=>{if(!pend)pend=requestAnimationFrame(mark)};
  function load(){getJSON('data/news.json').then(d=>{BAN=new Set(((d&&d.ban)||{}).syms||[]);later()}).catch(()=>{})}
  new MutationObserver(ms=>{if(ms.some(m=>[...m.addedNodes].some(n=>n.nodeType===1&&!n.classList.contains('bantag'))))later()})
    .observe(document.body,{childList:true,subtree:true});
  load();setInterval(load,10*60e3);document.addEventListener('visibilitychange',()=>{if(!document.hidden)load()});
})();

// ---- new in F&O: a "NEW" tag and a coloured name for NEWFO_DAYS trading days (weekdays) from the day a script joins F&O,
// on every page, and a line with all of them on the IV dashboard (also those with no IV yet).
// new_fo.csv (symbol,since) is filled by itself by collector/fetch_news.py when NSE's F&O list gets a new script.
const NEWFO_DAYS=5;
(function(){let NEW=new Map(),pend=0;
  const st=document.createElement('style');
  st.textContent='.newtag{display:inline-block;margin-left:5px;padding:0 4px;border-radius:4px;font-size:9.5px;font-weight:800;line-height:14px;vertical-align:middle;letter-spacing:.3px;color:#fff;background:#c2410c}'+
    'tr.newfo>td:first-child{background:color-mix(in srgb,#f59e0b 22%,var(--card))!important}'+
    '.newbar{margin-bottom:10px;padding:8px 12px;border-radius:8px;border:1px solid #f59e0b;background:color-mix(in srgb,#f59e0b 14%,var(--card));font-size:13px;line-height:1.5}';
  document.head.appendChild(st);
  const ist=()=>new Date(Date.now()+330*6e4).toISOString().slice(0,10);
  // weekdays from a to b, both counted
  const days=(a,b)=>{let n=0;for(let t=Date.parse(a),e=Date.parse(b);t<=e;t+=864e5){const w=new Date(t).getUTCDay();if(w&&w<6)n++}return n};
  const dm=d=>d.slice(8,10)+'-'+d.slice(5,7);
  function mark(){pend=0;
    document.querySelectorAll('.newtag').forEach(t=>{const h=t.closest('[data-s]');if(!h||!NEW.has(h.dataset.s))t.remove()});
    document.querySelectorAll('tr.newfo').forEach(r=>{if(!NEW.has(r.dataset.s))r.classList.remove('newfo')});
    if(!NEW.size)return;
    document.querySelectorAll('[data-s]').forEach(el=>{const s=el.dataset.s;if(!s||!NEW.has(s))return;
      const tr=el.tagName==='TR',host=tr?el.cells[0]:el;if(!host)return;if(tr)el.classList.add('newfo');
      if(host.querySelector('.newtag'))return;
      const t=document.createElement('span');t.className='newtag';t.textContent='NEW';t.title=L('New in F&O from ','F&O માં નવી, ')+dm(NEW.get(s))+L('',' થી');host.appendChild(t)})}
  const later=()=>{if(!pend)pend=requestAnimationFrame(mark)};
  function bar(){const old=document.querySelector('.newbar');if(old)old.remove();
    if(!NEW.size||!/(^|\/)(index(\.html)?)?$/.test(location.pathname))return;
    const m=document.querySelector('main');if(!m)return;
    const by={};[...NEW].forEach(([s,d])=>(by[d]??=[]).push(s));
    const d=document.createElement('div');d.className='newbar';
    d.innerHTML=Object.keys(by).sort().reverse().map(k=>'<b>🆕 '+L('New in F&amp;O from ','F&amp;O માં નવી સ્ક્રિપ્ટ, ')+dm(k)+L('',' થી')+' ('+by[k].length+'):</b> '+by[k].sort().map(s=>s.replace(/&/g,'&amp;')).join(', ')).join('<br>');
    m.prepend(d)}
  function load(){fetch('new_fo.csv?v='+Date.now()).then(r=>r.ok?r.text():null).then(t=>{if(t==null)return;const now=ist();NEW=new Map();
    t.trim().split(/\r?\n/).slice(1).forEach(l=>{const [s,d]=l.split(',');if(!s||!/^\d{4}-\d\d-\d\d$/.test(d||''))return;
      if(d<=now&&days(d,now)<=NEWFO_DAYS)NEW.set(s,d)});bar();later()}).catch(()=>{})}
  new MutationObserver(ms=>{if(NEW.size&&ms.some(m=>[...m.addedNodes].some(n=>n.nodeType===1&&!n.classList.contains('newtag')&&!n.classList.contains('bantag'))))later()})
    .observe(document.body,{childList:true,subtree:true});
  ready.then(load);setInterval(load,60*60e3);
})();

// ---- out of the F&O ban: an alert on every page, twice on a trading morning (9:00 to 9:07 and 9:08 to 9:15 IST), with the
// stocks that were in the ban list of the trading day before and are not in today's (news.json: ban.out).
// The second one replaces the first in the alert panel and opens it again.
(function(){const KEY='banOutSeen';let day='',out=null,askAt=0;
  const now=()=>{const d=new Date(Date.now()+(330+new Date().getTimezoneOffset())*6e4),z=n=>String(n).padStart(2,'0');
    return {day:d.getFullYear()+'-'+z(d.getMonth()+1)+'-'+z(d.getDate()),m:d.getHours()*60+d.getMinutes()}};
  const esc=s=>String(s).replace(/[&<>"]/g,c=>'&#'+c.charCodeAt(0)+';');
  function show(id){localStorage[KEY]=id;
    NTF.put({id:'ban'+day,ic:'✅',c:'up',go:'alerts.html#ban',t:L('Out of F&O ban today','આજે F&O બેનમાંથી બહાર')+' · '+out.length,
      b:'<b>'+out.map(esc).join(', ')+'</b><br>'+L('New F&O positions are allowed again.','હવે નવી F&O પોઝિશન લઈ શકાય.')})}
  async function tick(){const t=now();
    if(t.m<540||t.m>555)return;
    if(day!==t.day){                       // today's list not read yet: ask at most every 2 minutes
      if(Date.now()-askAt<115e3)return;askAt=Date.now();
      try{const b=((await getJSON('data/news.json'))||{}).ban;if(!b||b.date!==t.day||!b.out)return;out=b.out;day=t.day}catch(e){return}}
    const id=t.day+(t.m<548?'-1':'-2');
    if(!out.length||(localStorage[KEY]||'')>=id)return;show(id)}
  ready.then(()=>{tick();setInterval(tick,10e3);document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick()})});
})();

// ---- Live News + Market Eye: floating LIVE window on every page, and the live.html page
(function(){const sc=document.createElement('script');sc.src='live.js?v=1';document.body.appendChild(sc)})();
