// Live News + Market Eye. Loaded on every page by common.js.
// live.html shows both panes full size; every other page gets a "LIVE" button (bottom left) that opens them
// in a floating window that can be moved, resized and kept open while you work (like a trading terminal).
// Data: data/live_eye*.json + live_q.json (prices checked every 20 s), or every second straight from the live server
// (collector/live_stream.py) when it is running and data/live_news*.json (NSE + BSE filings every minute),
// written by collector/live_feed.py in market hours; the news also after hours from the news run.
(function(){
if(window.LIVE_LOADED)return;window.LIVE_LOADED=1;
const PAGE=(location.pathname.split('/').pop()||'index.html').replace('.html','')||'index';
const POLL=30e3;
const EV={DH:['Day High','દિવસનો હાઈ'],WH:['Week High','વીક હાઈ'],MH:['Month High','મંથ હાઈ'],YH:['52 Week High','52 વીક હાઈ'],OL:['Open = Low','ઓપન = લો'],
  R1:['R1 Breakout','R1 બ્રેકઆઉટ'],R2:['R2 Breakout','R2 બ્રેકઆઉટ'],R3:['R3 Breakout','R3 બ્રેકઆઉટ'],
  DL:['Day Low','દિવસનો લો'],WL:['Week Low','વીક લો'],ML:['Month Low','મંથ લો'],YL:['52 Week Low','52 વીક લો'],OH:['Open = High','ઓપન = હાઈ'],
  S1:['S1 Breakdown','S1 બ્રેકડાઉન'],S2:['S2 Breakdown','S2 બ્રેકડાઉન'],S3:['S3 Breakdown','S3 બ્રેકડાઉન']};
const EVTIP={DH:['New high of the day','આજનો નવો હાઈ'],WH:['Above the highest high of the last 5 trading days','છેલ્લા 5 ટ્રેડિંગ દિવસના હાઈ ઉપર'],MH:['Above the highest high of the last 21 trading days (1 month)','છેલ્લા 21 ટ્રેડિંગ દિવસ (1 મહિનો)ના હાઈ ઉપર'],
  YH:['Above the 52-week high','52 વીક હાઈ ઉપર'],OL:['Opened at the low of the day and is above it (after 09:20)','ઓપન એ જ દિવસનો લો, અને ભાવ ઉપર (09:20 પછી)'],
  R1:['Crossed pivot resistance R1 (from yesterday\'s high, low, close)','પિવોટ રેઝિસ્ટન્સ R1 તોડ્યો (ગઈકાલના હાઈ, લો, ક્લોઝ પરથી)'],R2:['Crossed pivot resistance R2','પિવોટ રેઝિસ્ટન્સ R2 તોડ્યો'],R3:['Crossed pivot resistance R3','પિવોટ રેઝિસ્ટન્સ R3 તોડ્યો'],
  DL:['New low of the day','આજનો નવો લો'],WL:['Below the lowest low of the last 5 trading days','છેલ્લા 5 ટ્રેડિંગ દિવસના લો નીચે'],ML:['Below the lowest low of the last 21 trading days (1 month)','છેલ્લા 21 ટ્રેડિંગ દિવસ (1 મહિનો)ના લો નીચે'],
  YL:['Below the 52-week low','52 વીક લો નીચે'],OH:['Opened at the high of the day and is below it (after 09:20)','ઓપન એ જ દિવસનો હાઈ, અને ભાવ નીચે (09:20 પછી)'],
  S1:['Broke pivot support S1','પિવોટ સપોર્ટ S1 તોડ્યો'],S2:['Broke pivot support S2','પિવોટ સપોર્ટ S2 તોડ્યો'],S3:['Broke pivot support S3','પિવોટ સપોર્ટ S3 તોડ્યો']};
const BULL=['DH','WH','MH','YH','OL','R1','R2','R3'],BEAR=['DL','WL','ML','YL','OH','S1','S2','S3'];
const CAT={res:['Results','રિઝલ્ટ'],ord:['Orders','ઓર્ડર'],deal:['M&A / Stake','મર્જર / હિસ્સો'],blk:['Bulk / Block deals','બલ્ક / બ્લોક ડીલ'],ca:['Dividend / Bonus / Funds','ડિવિડન્ડ / બોનસ / ફંડ'],
  mgmt:['Management','મેનેજમેન્ટ'],rate:['Rating','રેટિંગ'],brd:['Board / AGM','બોર્ડ / AGM'],reg:['Legal / SEBI','કાનૂની / SEBI'],meet:['Analyst meet','એનાલિસ્ટ મીટ'],oth:['Other','અન્ય'],mkt:['Market news','માર્કેટ ન્યૂઝ']};
const TABS=['all','res','ord','deal','blk','ca','mgmt','reg','brd','mkt'];
const esc=t=>String(t??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
const st=JSON.parse(localStorage.liveSt||'{}');const save=()=>localStorage.liveSt=JSON.stringify(st);
st.evOn=st.evOn||[...BULL,...BEAR];st.tab=st.tab||'all';st.hide=st.hide??true;st.fo=st.fo??false;st.grp=st.grp||'';
let EYE=null,Q=null,NEWS=null,MKT=null,SEG={},seenNews=null,timer=0;
function istNow(){return new Date(Date.now()+(330+new Date().getTimezoneOffset())*6e4)}
function ago(t){const d=new Date(t.replace(' ','T')+'+05:30'),m=Math.round((Date.now()-d)/6e4);
  if(m<1)return L('just now','હમણાં');if(m<60)return m+L(' min ago',' મિનિટ પહેલાં');const h=Math.floor(m/60);if(h<24)return h+L(' hr ago',' કલાક પહેલાં');
  return dmy(t.slice(0,10))+' '+t.slice(11,16)}
async function fetchLive(f){await ready;const t=await netText('data/'+f);return JSON.parse(t)}
const css=`
.lv-wrap{display:flex;flex-direction:column;min-height:0;height:100%}
.lv-bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 10px;border-bottom:1px solid var(--line);background:var(--soft)}
.lv-bar input,.lv-bar select{padding:4px 8px;font-size:13px}.lv-bar input[type=search]{flex:1;min-width:170px}
.lv-bar label{font-size:12.5px;display:flex;gap:4px;align-items:center;white-space:nowrap;color:var(--mute);font-weight:600}
.lv-tabs{display:flex;gap:4px;overflow-x:auto;padding:6px 10px;border-bottom:1px solid var(--line);scrollbar-width:thin}
.lv-tabs button{padding:3px 10px;font-size:12.5px;border-radius:14px;white-space:nowrap;font-weight:600}
.lv-tabs button b{font-weight:700;opacity:.75;margin-left:3px;font-size:11px}
.lv-list{overflow:auto;flex:1;min-height:0}
.lv-n{padding:8px 12px;border-bottom:1px solid var(--line)}
.lv-n .m{font-size:11.5px;color:var(--mute);font-weight:600;display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.lv-n .m .c{padding:0 7px;border-radius:9px;background:color-mix(in srgb,var(--acc) 13%,var(--card));color:var(--acc)}
.lv-n .m .c.res{background:color-mix(in srgb,var(--warn) 18%,var(--card));color:var(--warn)}
.lv-n .m .c.ord,.lv-n .m .c.blk{background:color-mix(in srgb,var(--up) 15%,var(--card));color:var(--up)}
.lv-n .m .c.reg{background:color-mix(in srgb,var(--down) 15%,var(--card));color:var(--down)}
.lv-n .h{margin-top:3px;font-size:13.5px;line-height:1.45;font-weight:600}
.lv-n .h a.co{font-weight:800;color:var(--acc);text-decoration:underline;margin-right:5px}
.lv-n .h .pc{font-weight:800;margin-right:6px;font-size:12.5px}
.lv-n .fo{font-size:10px;font-weight:800;border:1px solid var(--line);border-radius:5px;padding:0 4px;color:var(--ink)}
.lv-n.pos{box-shadow:inset 4px 0 0 var(--up)}.lv-n.neg{box-shadow:inset 4px 0 0 var(--down)}
.lv-n .im{display:inline-block;font-size:11.5px;font-weight:800;border-radius:6px;padding:0 6px;margin-right:6px;vertical-align:1px}
.lv-n .im.pos,.lvf .im.pos{color:var(--up);background:color-mix(in srgb,var(--up) 13%,var(--card))}.lv-n .im.neg,.lvf .im.neg{color:var(--down);background:color-mix(in srgb,var(--down) 13%,var(--card))}
.lv-n .sx{font-size:11.5px;color:var(--mute);margin-top:3px;font-weight:600}.lv-n .sx b{color:var(--ink)}
#lvFlash{position:fixed;left:16px;bottom:62px;z-index:41;display:flex;flex-direction:column;gap:8px;width:min(400px,calc(100vw - 32px))}
body.app #lvFlash{left:228px}
@media (max-width:860px){body.app #lvFlash{left:12px}}
.lvf{background:var(--card);border:2px solid var(--warn);border-radius:12px;box-shadow:0 8px 28px rgba(0,0,0,.3);padding:9px 12px;font-size:13px;cursor:pointer;animation:lvin .3s ease-out}
.lvf.pos{border-color:var(--up)}.lvf.neg{border-color:var(--down)}
.lvf .t{display:flex;gap:6px;align-items:center;font-weight:800;font-size:12px;color:var(--mute)}.lvf .t b{color:var(--ink);font-size:14px}.lvf .t .x{margin-left:auto;border:0;background:none;padding:0 4px;font-size:14px}
.lvf .im{display:inline-block;font-size:11px;font-weight:800;border-radius:6px;padding:0 6px}
.lvf .h{margin-top:3px;font-weight:600;line-height:1.4}.lvf .sx{font-size:11.5px;color:var(--mute);margin-top:2px}
@keyframes lvin{from{transform:translateY(12px);opacity:0}}
#lvCrit{position:fixed;right:16px;top:70px;z-index:42;display:flex;flex-direction:column;gap:8px;width:min(420px,calc(100vw - 32px));max-height:calc(100vh - 90px);overflow:auto}
.lvc{background:var(--card);border:3px solid var(--down);border-radius:12px;box-shadow:0 10px 32px rgba(0,0,0,.35);padding:10px 12px;font-size:13px;animation:lvin .3s ease-out}
.lvc .t{display:flex;gap:6px;align-items:center;white-space:nowrap;font-weight:800;font-size:12px;color:var(--down)}.lvc .t b{color:var(--ink);font-size:15px}.lvc .t .k{background:var(--down);color:#fff;border-radius:6px;padding:1px 7px;font-size:11.5px}
.lvc .t .tm{margin-left:auto;color:var(--mute);font-weight:600}
.lvc .h{margin-top:5px;font-weight:600;line-height:1.4}.lvc .h a{color:var(--acc)}.lvc .sx{font-size:11.5px;color:var(--mute);margin-top:3px}
.lvc .b{display:flex;gap:8px;justify-content:flex-end;margin-top:7px}.lvc .b button{padding:4px 12px;font-weight:800;font-size:12.5px}
.lv-new{animation:lvflash 2.5s ease-out}
@keyframes lvflash{from{background:color-mix(in srgb,var(--warn) 30%,var(--card))}to{background:transparent}}
.lv-st{font-size:11.5px;color:var(--mute);padding:5px 10px;border-top:1px solid var(--line);display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap}
.lv-st .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--up);margin-right:4px;animation:lvp 1.6s infinite}
.lv-st .dot.off{background:var(--mute);animation:none}
@keyframes lvp{50%{opacity:.25}}
table.lv-eye{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:13px}
table.lv-eye th{position:sticky;top:0;z-index:1;padding:6px 8px;text-align:left}
table.lv-eye td{padding:4px 8px;border-bottom:1px solid var(--line);white-space:nowrap;font-weight:700;background:transparent!important}
table.lv-eye td:first-child{background:transparent!important}
table.lv-eye .num{text-align:right}
table.lv-eye tr.b td{color:var(--up)} table.lv-eye tr.s td{color:var(--down)}
table.lv-eye tr.b td.e{background:color-mix(in srgb,var(--up) 9%,transparent)!important}
table.lv-eye tr.s td.e{background:color-mix(in srgb,var(--down) 9%,transparent)!important}
.lv-br{display:flex;gap:10px;font-size:12px;font-weight:700;align-items:center}
.lv-br .up,.lv-br .down{white-space:nowrap}
.lv-evp{position:absolute;z-index:3;background:var(--card);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.25);padding:8px;display:grid;grid-template-columns:1fr 1fr;gap:2px 10px;font-size:12.5px}
.lv-evp label{display:flex;gap:5px;align-items:center;padding:2px 4px;cursor:pointer;font-weight:600;color:var(--ink)!important}
.lv-evp .hd{font-weight:800;padding:4px;border-radius:6px;color:#fff;text-align:center}
.lv-evp .hb{background:var(--up)}.lv-evp .hs{background:var(--down)}
.lv-evp .ft{grid-column:1/3;display:flex;gap:6px;justify-content:flex-end;margin-top:4px}
.lv-evp .ft button{font-size:12px;padding:3px 9px}
.lv-empty{padding:16px;color:var(--mute);font-size:13px}
#lvBtn{position:fixed;left:16px;bottom:16px;z-index:38;border-radius:20px;padding:7px 14px;font-weight:800;font-size:13px;background:var(--card);border:2px solid var(--acc);color:var(--acc);box-shadow:0 4px 14px rgba(0,0,0,.2);display:flex;gap:6px;align-items:center}
#lvBtn .dot{width:8px;height:8px;border-radius:50%;background:var(--down);animation:lvp 1.4s infinite}
body.app #lvBtn{left:228px}
@media (max-width:860px){body.app #lvBtn{left:12px;bottom:12px}}
.lv-win{position:fixed;z-index:39;background:var(--card);border:1px solid color-mix(in srgb,var(--acc) 40%,var(--line));border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.35);display:flex;flex-direction:column;overflow:hidden;resize:both;min-width:300px;min-height:220px;max-width:100vw;max-height:100vh}
.lv-win .lv-h{display:flex;align-items:center;gap:6px;padding:6px 8px 6px 12px;background:color-mix(in srgb,var(--acc) 12%,var(--card));cursor:move;user-select:none;border-bottom:1px solid var(--line)}
.lv-win .lv-h .t{font-weight:800;font-size:13.5px;margin-right:auto;display:flex;gap:6px;align-items:center}
.lv-win .lv-h .t i{font-style:normal;font-size:10px;color:#fff;background:var(--down);border-radius:4px;padding:1px 5px;letter-spacing:.06em}
.lv-win .lv-h button{padding:2px 9px;font-size:12.5px;font-weight:700}
.lv-win .lv-h a{font-size:12px;font-weight:700;text-decoration:none;padding:2px 6px}
.lv-win .lv-body{flex:1;min-height:0;display:flex;flex-direction:column}
@media (max-width:700px){.lv-win{left:0!important;right:0;top:auto!important;bottom:0;width:100vw!important;height:70vh!important;border-radius:12px 12px 0 0;resize:none}}
`;
const sty=document.createElement('style');sty.textContent=css;document.head.appendChild(sty);
fetch('segments.csv').then(r=>r.ok?r.text():'').then(t=>{t.trim().split('\n').slice(1).forEach(l=>{const [s,g]=l.trim().split(',');if(s&&g)SEG[s]=g});IMC=new WeakMap();drawNews();
  document.querySelectorAll('.lv-grp').forEach(fillGroups)}).catch(()=>{});
function fillGroups(sel){const gs=[...new Set(Object.values(SEG))].filter(g=>g!=='INDICES').sort();
  sel.innerHTML=`<option value="">${L('All F&O stocks','બધા F&O સ્ટોક')}</option>`+gs.map(g=>`<option${g===st.grp?' selected':''}>${esc(g)}</option>`).join('')}
// ---------------- Market Eye
function eyePane(el){
  el.innerHTML=`<div class="lv-wrap"><div class="lv-bar">
    <select class="lv-grp" title="${L('Which stocks','કયા સ્ટોક')}"></select>
    <select class="lv-side"><option value="">${L('Bullish + Bearish','બુલિશ + બેરિશ')}</option><option value="b">${L('Bullish only','ફક્ત બુલિશ')}</option><option value="s">${L('Bearish only','ફક્ત બેરિશ')}</option></select>
    <button class="lv-evb" type="button">${L('Events','ઇવેન્ટ')} ▾</button>
    <input type="search" class="lv-q" placeholder="${L('Symbol…','સ્ક્રિપ્ટ…')}" style="max-width:130px">
    <span class="lv-br"></span></div>
    <div class="lv-list"><table class="lv-eye"><thead><tr><th>${L('Symbol','સ્ક્રિપ્ટ')}</th><th class="num">LTP</th><th class="num">%${L('Chg','ફેરફાર')}</th><th>${L('Event','ઇવેન્ટ')}</th><th>${L('Time','સમય')}</th></tr></thead><tbody></tbody></table></div>
    <div class="lv-st"></div></div>`;
  fillGroups(el.querySelector('.lv-grp'));
  const side=el.querySelector('.lv-side');side.value=st.side||'';
  el.querySelector('.lv-grp').onchange=e=>{st.grp=e.target.value;save();drawEye()};
  side.onchange=()=>{st.side=side.value;save();drawEye()};
  el.querySelector('.lv-q').oninput=drawEye;
  el.querySelector('.lv-evb').onclick=e=>{e.stopPropagation();evPicker(el,e.currentTarget)};
  drawEye();
}
function evPicker(el,btn){let p=el.querySelector('.lv-evp');if(p){p.remove();return}
  p=document.createElement('div');p.className='lv-evp';
  const row=c=>`<label title="${esc(L(...EVTIP[c]))}"><input type="checkbox" value="${c}"${st.evOn.includes(c)?' checked':''}>${L(...EV[c])}</label>`;
  p.innerHTML=`<div class="hd hb">${L('Bullish','બુલિશ')}</div><div class="hd hs">${L('Bearish','બેરિશ')}</div>`+BULL.map((c,i)=>row(c)+row(BEAR[i])).join('')+
    `<div class="ft"><button type="button" data-a="all">${L('All','બધા')}</button><button type="button" data-a="big">${L('No day high/low','દિવસ હાઈ/લો વગર')}</button><button type="button" class="on" data-a="ok">OK</button></div>`;
  const wrap=el.querySelector('.lv-wrap');wrap.style.position='relative';p.style.top=(btn.offsetTop+btn.offsetHeight+4)+'px';p.style.left=Math.max(4,btn.offsetLeft-60)+'px';wrap.appendChild(p);
  p.onchange=()=>{st.evOn=[...p.querySelectorAll('input:checked')].map(i=>i.value);save();drawEye()};
  p.onclick=e=>{e.stopPropagation();const a=e.target.dataset.a;if(!a)return;
    if(a==='all')st.evOn=[...BULL,...BEAR];if(a==='big')st.evOn=[...BULL,...BEAR].filter(c=>c!=='DH'&&c!=='DL');
    if(a==='ok'){p.remove();return}save();p.querySelectorAll('input').forEach(i=>i.checked=st.evOn.includes(i.value));drawEye()};
  setTimeout(()=>document.addEventListener('click',function off(e){if(!p.contains(e.target)){p.remove();document.removeEventListener('click',off)}}),0)}
function drawEye(){document.querySelectorAll('[data-live=eye]').forEach(el=>{const tb=el.querySelector('tbody');if(!tb)return;
  const stl=el.querySelector('.lv-st'),br=el.querySelector('.lv-br');
  if(!EYE){tb.innerHTML='';el.querySelector('.lv-list').insertAdjacentHTML('beforeend','');stl.innerHTML=`<span>${L('Loading…','લોડ થાય છે…')}</span>`;return}
  const q=(el.querySelector('.lv-q').value||'').trim().toUpperCase(),on=new Set(st.evOn),sd=st.side||'';
  const list=[];for(let i=EYE.ev.length-1;i>=0&&list.length<600;i--){const e=EYE.ev[i],c=e[4],b=BULL.includes(c);
    if(!on.has(c)||(sd==='b'&&!b)||(sd==='s'&&b))continue;if(q&&!e[1].includes(q))continue;if(st.grp&&SEG[e[1]]!==st.grp)continue;list.push([e,i])}
  const fresh=EYE._new||0;
  tb.innerHTML=list.length?list.map(([e,i])=>{const b=BULL.includes(e[4]);return `<tr class="${b?'b':'s'}${['DH','DL'].includes(e[4])?'':' big'}${i>=EYE.ev.length-fresh?' lv-new':''}"><td>${esc(e[1])}</td><td class="num">${f(e[2])}</td><td class="num">${e[3]==null?'':(e[3]>0?'+':'')+e[3].toFixed(2)}</td><td class="e" title="${esc(L(...EVTIP[e[4]]))}">${L(...EV[e[4]]).toUpperCase()}</td><td${e[5]?` class="mute" title="${esc(L('Happened earlier today, before the live watch started; time shown is when it was first seen','લાઇવ વોચ શરૂ થયું એ પહેલાં આજે બન્યું; સમય એ પહેલી વાર જોયાનો'))}"`:''}>${dmy(EYE.day)} ${e[5]?'≤ ':''}${e[0]}</td></tr>`}).join('')
    :`<tr><td colspan="5" class="lv-empty">${L('No events yet for this choice.','આ પસંદગી માટે હજુ કોઈ ઇવેન્ટ નથી.')}</td></tr>`;
  drawBreadth(el,list.length)})}
// breadth: stocks now at their day high / low, from the latest prices (redrawn every second when live)
function drawBreadth(only,count){(only?[only]:document.querySelectorAll('[data-live=eye]')).forEach(el=>{const br=el.querySelector('.lv-br'),stl=el.querySelector('.lv-st');if(!br||!EYE)return;
  if(count==null)count=+(el.dataset.cnt||0);else el.dataset.cnt=count;
  let up=0,dn=0,hi=0,lo=0;for(const [s,v] of Object.entries(Q&&Q.q||{})){if(st.grp&&SEG[s]!==st.grp)continue;if(v[1]>0)up++;else if(v[1]<0)dn++;if(v[2]===1)hi++;if(v[2]===-1)lo++}
  br.innerHTML=`<span class="up" title="${L('Stocks up today','આજે વધેલા')}">▲ ${up}</span><span class="down" title="${L('Stocks down today','આજે ઘટેલા')}">▼ ${dn}</span><span class="up" title="${L('At the day high right now','અત્યારે દિવસના હાઈ પર')}">${L('At high','હાઈ પર')} ${hi}</span><span class="down" title="${L('At the day low right now','અત્યારે દિવસના લો પર')}">${L('At low','લો પર')} ${lo}</span>`;
  stl.innerHTML=status(EYE.t,25)+`<span>${count} ${L('events','ઇવેન્ટ')} · ${EYE.live&&streaming()?L('live, every second','લાઇવ, દર સેકન્ડે'):L('updates every 30 sec','દર 30 સેકન્ડે અપડેટ')}${EYE.src?' · '+EYE.src:''}</span>`})}
function status(t,staleMin){if(!t)return '<span><span class="dot off"></span>'+L('No data yet','હજુ ડેટા નથી')+'</span>';
  const d=new Date(t.replace(' ','T')+'+05:30'),age=(Date.now()-d)/6e4,now=istNow(),m=now.getHours()*60+now.getMinutes(),open=now.getDay()>0&&now.getDay()<6&&m>=555&&m<=930;
  const live=age<staleMin/10+1.5;
  return `<span><span class="dot${live?'':' off'}"></span>${live?L('LIVE','લાઇવ'):open&&age>3?L('Waiting for the next update','આગલા અપડેટની રાહ'):L('Market closed','માર્કેટ બંધ')} · ${L('updated','અપડેટ')} ${dmy(t.slice(0,10))} ${t.slice(11,19)}</span>`}
// ---------------- news impact: positive / negative, and which stocks and sector it touches
// Word rules on the headline and filing type (no AI, no guess about results numbers: a result filing alone is neutral).
const POS=[[/\b(bag|bags|bagged|wins?|won|secures?|secured|receives?|received|gets?)\b.{0,40}\b(order|contract|project|award|loa)s?\b|\b(order|contract)s? (worth|win|inflow|book)|letter of award|work order|purchase order/i,['Order win','ઓર્ડર મળ્યો']],
  [/\b(net )?profit\b.{0,25}\b(rise|rises|rose|up|jump|jumps|surge|surges|grow|grows|soar|soars|doubles?|higher)|\b(revenue|sales|income|ebitda)\b.{0,25}\b(rise|rises|rose|up|jump|surge|grow|higher|record)|record (high|profit|revenue|sales)|beats? estimates/i,['Profit / sales up','નફો / વેચાણ વધ્યું']],
  [/\bdividend\b|\bbonus\b|buy.?back|stock split|sub-division/i,['Dividend / bonus / buyback','ડિવિડન્ડ / બોનસ / બાયબેક']],
  [/usfda (approval|nod)|\b(approval|nod) (from|by) (usfda|dcgi|cdsco|sebi|rbi|nhai)|establishment inspection report|\beir\b|zero observation|clean chit|favourable (order|ruling)|wins? (case|arbitration)/i,['Approval / relief','મંજૂરી / રાહત']],
  [/upgrade[sd]?\b|raises? (target|guidance|stake)|increases? stake|acquires? stake|promoter.{0,20}(buy|bought|acquire|increase)|(bulk|block) deal: .{0,80} bought/i,['Upgrade / stake buying','અપગ્રેડ / હિસ્સો ખરીદી']],
  [/capacity (addition|expansion)|commission(s|ed|ing)\b|expansion|new plant|launch(es|ed)?\b|partnership|tie.?up|\bmou\b|joint venture|signs? .{0,30}(agreement|deal|ppa)|power purchase/i,['Expansion / new business','વિસ્તરણ / નવો ધંધો']]];
const NEG=[[/\b(net )?loss\b|profit\b.{0,25}\b(fall|falls|fell|drop|drops|decline|declines|down|slump|plunge|lower)|\b(revenue|sales|income|ebitda)\b.{0,25}\b(fall|fell|drop|decline|down|lower)|misses? estimates|weak (quarter|results|guidance)|lowers? guidance/i,['Profit / sales down','નફો / વેચાણ ઘટ્યું']],
  [/penalt(y|ies)|\bfined?\b|show.?cause|\braid|search (and|&) seizure|income tax search|\bfraud|\bprobe|investigation|sebi (order|bans?)|\bban(s|ned)?\b|suspension|tax demand|gst demand|demand notice|\barrest/i,['Penalty / probe / demand','દંડ / તપાસ / માંગણી']],
  [/warning letter|form 483|\b483\b|import alert|observations?\b.{0,20}(usfda|fda)|official action indicated|\boai\b|recall/i,['USFDA warning / observations','USFDA ચેતવણી / ઓબ્ઝર્વેશન']],
  [/\bdefault|insolvency|\bnclt\b|winding up|downgrade[sd]?\b|rating (cut|lowered)|outlook (negative|revised to negative)/i,['Default / downgrade','ડિફોલ્ટ / ડાઉનગ્રેડ']],
  [/(resign|resignation|cessation|steps? down|quits?).{0,60}\b(ceo|cfo|md|managing director|auditor|chairman|whole.?time director)|\b(ceo|cfo|md|auditor|chairman)\b.{0,40}(resign|resignation|cessation|steps? down|quits?)/i,['Top management / auditor exit','ટોપ મેનેજમેન્ટ / ઓડિટર રાજીનામું']],
  [/pledge(d)? (shares|of shares)|invocation of pledge|promoter.{0,20}(sell|sold|offload|stake sale)|stake sale|(bulk|block) deal: .{0,80} sold/i,['Pledge / stake selling','ગીરવે / હિસ્સો વેચાણ']],
  [/\bfire\b|explosion|accident|\bstrike\b|lock.?out|shut.?down|plant closure|cyber.?attack|ransomware/i,['Fire / strike / shutdown','આગ / હડતાળ / બંધ']]];
let IMC=new WeakMap();
function impact(x){if(IMC.has(x))return IMC.get(x);const t=(x.h||'')+' '+(x.sub||'');let p=null,n=null;
  for(const [rx,w] of POS)if(rx.test(t)){p=w;break}
  for(const [rx,w] of NEG)if(rx.test(t)){n=w;break}
  const v=p&&!n?1:n&&!p?-1:0;
  // stocks the news names, and other F&O stocks of the same sector that can move with it
  const syms=(x.ss&&x.ss.length?x.ss:x.s?[x.s]:[]).filter(Boolean),sec=[...new Set(syms.map(s=>SEG[s]).filter(g=>g&&g!=='INDICES'))];
  const peers=sec.length?Object.keys(SEG).filter(s=>SEG[s]===sec[0]&&!syms.includes(s)).slice(0,6):[];
  const r={v,why:v>0?p:v<0?n:null,syms,sec,peers};IMC.set(x,r);return r}
const imTag=m=>m.v?`<span class="im ${m.v>0?'pos':'neg'}" title="${esc(L(...m.why))}">${m.v>0?'▲ '+L('Positive','પોઝિટિવ'):'▼ '+L('Negative','નેગેટિવ')}: ${esc(L(...m.why))}</span>`:'';
const imLine=m=>m.sec.length?`<div class="sx">${L('Sector','સેક્ટર')}: <b>${esc(m.sec.join(', '))}</b>${m.syms.length>1?' · '+L('Stocks','સ્ટોક')+': '+m.syms.map(esc).join(', '):''}${m.peers.length?' · '+L('May also move','આ પણ હાલી શકે')+': '+m.peers.map(esc).join(', '):''}</div>`:'';
// ---------------- Live News
function newsPane(el){
  el.innerHTML=`<div class="lv-wrap"><div class="lv-bar"><input type="search" class="lv-q" placeholder="${L('Search company or news…','કંપની કે ન્યૂઝ શોધો…')}">
    <label title="${L('Only F&O stocks','ફક્ત F&O સ્ટોક')}"><input type="checkbox" class="lv-fo"${st.fo?' checked':''}>F&amp;O</label>
    <label title="${L('Hide routine filings: trading window, newspaper ads, share certificates, ESOP …','રૂટિન ફાઇલિંગ છુપાવો: ટ્રેડિંગ વિન્ડો, છાપાની જાહેરાત, શેર સર્ટિફિકેટ, ESOP …')}"><input type="checkbox" class="lv-hide"${st.hide?' checked':''}>${L('Hide routine','રૂટિન છુપાવો')}</label>
    <select class="lv-im" title="${L('Positive / negative news','પોઝિટિવ / નેગેટિવ ન્યૂઝ')}"><option value="">${L('All news','બધા ન્યૂઝ')}</option><option value="1">▲ ${L('Positive','પોઝિટિવ')}</option><option value="-1">▼ ${L('Negative','નેગેટિવ')}</option><option value="x">▲▼ ${L('Positive or negative','પોઝિટિવ કે નેગેટિવ')}</option></select>
    <label title="${L('Pop-up on every page when important F&O news comes (positive / negative, result, order, deal)','મહત્વના F&O ન્યૂઝ આવે ત્યારે દરેક પેજ પર પોપ-અપ (પોઝિટિવ / નેગેટિવ, રિઝલ્ટ, ઓર્ડર, ડીલ)')}"><input type="checkbox" class="lv-fl"${st.flash!==false?' checked':''}>⚡ ${L('Flash','ફ્લેશ')}</label></div>
    <div class="lv-tabs"></div><div class="lv-list"></div><div class="lv-st"></div></div>`;
  el.querySelector('.lv-q').oninput=drawNews;
  el.querySelector('.lv-fo').onchange=e=>{st.fo=e.target.checked;save();drawNews()};
  el.querySelector('.lv-hide').onchange=e=>{st.hide=e.target.checked;save();drawNews()};
  const im=el.querySelector('.lv-im');im.value=st.im||'';im.onchange=()=>{st.im=im.value;save();drawNews()};
  el.querySelector('.lv-fl').onchange=e=>{st.flash=e.target.checked;save()};
  el.querySelector('.lv-tabs').onclick=e=>{const b=e.target.closest('button');if(!b)return;st.tab=b.dataset.t;save();drawNews()};
  drawNews();
}
function allNews(){const out=(NEWS&&NEWS.items||[]).map(x=>x);
  // general market headlines from the news run (RSS: ET, Moneycontrol, Mint …)
  // (old file, only until the live run sends the headlines itself as 'mkt' items)
  if(!out.some(x=>x.c==='mkt'))(MKT&&MKT.news||[]).forEach((n,i)=>out.push({id:'M'+i+n.ts,t:(n.ts||'')+':00',s:(n.syms||[])[0]||'',n:'',h:n.t,c:'mkt',src:n.src,u:n.link,z:0,fo:(n.syms||[]).length?1:0,mk:1,lvl:n.lvl,ss:n.syms||[]}));
  return out.filter(x=>x.t).sort((a,b)=>a.t<b.t?1:-1)}
function drawNews(){document.querySelectorAll('[data-live=news]').forEach(el=>{const box=el.querySelector('.lv-list');if(!box)return;
  const stl=el.querySelector('.lv-st'),tabs=el.querySelector('.lv-tabs');
  if(!NEWS&&!MKT){box.innerHTML=`<div class="lv-empty">${L('Loading…','લોડ થાય છે…')}</div>`;return}
  const q=(el.querySelector('.lv-q').value||'').trim().toLowerCase(),items=allNews();
  const imf=st.im||'';
  const base=items.filter(x=>(!st.hide||!x.z)&&(!st.fo||x.fo)&&(!q||(x.s+' '+x.n+' '+x.h+' '+(x.sub||'')).toLowerCase().includes(q))&&
    (!imf||(imf==='x'?impact(x).v!==0:impact(x).v===+imf)));
  const cnt={all:base.filter(x=>!x.mk).length};base.forEach(x=>cnt[x.c]=(cnt[x.c]||0)+1);
  tabs.innerHTML=TABS.map(t=>`<button type="button" data-t="${t}" class="${st.tab===t?'on':''}">${t==='all'?L('All filings','બધી ફાઇલિંગ'):L(...CAT[t])}<b>${cnt[t]||0}</b></button>`).join('');
  const list=base.filter(x=>st.tab==='all'?!x.mk:x.c===st.tab).slice(0,400);
  const q2=Q&&Q.q||{};
  box.innerHTML=list.length?list.map(x=>{const p=x.s&&q2[x.s],pc=p&&p[1]!=null?`<span class="pc ${p[1]>0?'up':p[1]<0?'down':'mute'}">(${p[1]>0?'+':''}${p[1].toFixed(2)}%)</span>`:'';
    const nm=x.mk?(x.s?`<a class="co">${esc(x.s)}</a>`:''):`<a class="co" ${x.u?`href="${/^https?:\/\//i.test(x.u)?esc(x.u):'#'}" target="_blank" rel="noopener"`:''} title="${esc(x.n)}">${esc(x.s||x.n)}</a>`;
    const head=x.mk?`<a href="${/^https?:\/\//i.test(x.u)?esc(x.u):'#'}" target="_blank" rel="noopener" style="color:var(--ink);text-decoration:none">${esc(x.h)}</a>`:esc(x.h);
    const m=impact(x);
    return `<div class="lv-n${m.v>0?' pos':m.v<0?' neg':''}${seenNews&&!seenNews.has(x.id)?' lv-new':''}"><div class="m"><span>${ago(x.t)}</span>|<span class="c ${x.c}">${L(...(CAT[x.c]||CAT.oth))}</span>${x.sub&&!x.mk?`<span title="${esc(x.sub)}">${esc(x.sub.slice(0,60))}</span>`:''}<span>· ${esc(x.src)}</span>${x.fo&&!x.mk?'<span class="fo">F&amp;O</span>':''}${x.u&&!x.mk?`<a href="${/^https?:\/\//i.test(x.u)?esc(x.u):'#'}" target="_blank" rel="noopener">PDF</a>`:''}</div>
      <div class="h">${nm}${pc}${imTag(m)}${head}</div>${imLine(m)}</div>`}).join('')
    :`<div class="lv-empty">${L('Nothing here for this choice.','આ પસંદગીમાં કંઈ નથી.')}</div>`;
  const ok=NEWS&&NEWS.ok||{};
  stl.innerHTML=status(NEWS&&NEWS.t,60)+`<span>NSE ${ok.nse?ok.nse.slice(11):'-'} · BSE ${ok.bse?ok.bse.slice(11):'-'} · ${L('Deals','ડીલ')} ${ok.deals?ok.deals.slice(11):'-'} · ${L('Web','વેબ')} ${ok.web?ok.web.slice(11):'-'}</span>`})}
// ---------------- polling
// Data use: the full files come once (and are kept in this browser), after that only the small update
// files: events of the last 90 s every 30 s, news of the last 5 min every 90 s, prices every 3 min.
// Nothing is downloaded while the window is closed or the browser tab is hidden.
const LS={get(k){try{return JSON.parse(localStorage[k]||'null')}catch(e){return null}},set(k,v){try{localStorage[k]=JSON.stringify(v)}catch(e){try{localStorage.removeItem(k)}catch(x){}}}};
async function loadEye(){const d=await fetchLive('live_eye_d.json');SRV=d.ws&&ageMin(d.t)<1.5?d.ws:'';let e=EYE||LS.get('lvEye');
  const first=d.n-d.ev.length;  // the update file covers 90 s: a copy older than that needs the full file
  if(!e||e.day!==d.day||e.n<first||e.n>d.n){e=await fetchLive('live_eye.json');if(e.day!==d.day||e.n<first)e={day:d.day,n:first,ev:[]}}
  const add=d.ev.slice(Math.max(0,e.n-first));e.ev=e.ev.concat(add);e.n=d.n;e.t=d.t;e.src=d.src;
  if(e.ev.length>2500)e.ev=e.ev.slice(-2500);
  e._new=EYE&&EYE.day===e.day?add.length:0;EYE=e;LS.set('lvEye',{day:e.day,n:e.n,t:e.t,src:e.src,ev:e.ev})}
async function loadNews(){const d=await fetchLive('live_news_d.json');let n=NEWS||LS.get('lvNews');
  // the update file has the last 5 minutes: an older copy needs the full file first
  if(!n||!n.t||(new Date(d.t.replace(' ','T'))-new Date(n.t.replace(' ','T')))>4*6e4)n=await fetchLive('live_news.json');
  const m=new Map(n.items.map(x=>[x.id,x]));d.items.forEach(x=>m.set(x.id,x));
  const cut=new Date(Date.now()-4*864e5).toISOString().slice(0,10);
  n={t:d.t>n.t?d.t:n.t,ok:d.ok||n.ok,items:[...m.values()].filter(x=>x.t>=cut).sort((a,b)=>a.t<b.t?1:-1).slice(0,1500)};
  if(NEWS)seenNews=new Set(NEWS.items.map(x=>x.id));NEWS=n;LS.set('lvNews',n);if(!seenNews)seenNews=new Set(n.items.map(x=>x.id))}
// ---------------- real-time prices from the live server (collector/live_stream.py, every second)
// The server's address comes in live_eye_d.json. When it cannot be reached, the files above are used as before.
let SRV='',WS=null,wsLast=0,wsFail=0,wsDraw=0;
const ageMin=t=>t?(Date.now()-new Date(t.replace(' ','T')+'+05:30'))/6e4:1e9;
function streaming(){return !!WS&&WS.readyState===1&&Date.now()-wsLast<15e3}
function stopStream(){if(WS){const w=WS;WS=null;try{w.close()}catch(e){}}}
async function startStream(){if(WS||!SRV||Date.now()-wsFail<60e3||!window.WebSocket)return;
  let tok='';try{if(typeof SB!=='undefined'&&SB){const {data}=await SB.auth.getSession();tok=data&&data.session?data.session.access_token:''}}catch(e){}
  if(WS)return;let w;try{w=new WebSocket(SRV+'?t='+encodeURIComponent(tok))}catch(e){wsFail=Date.now();return}
  WS=w;wsLast=Date.now();
  w.onmessage=m=>{let j;try{j=JSON.parse(m.data)}catch(e){return}wsLast=Date.now();
    if(j.k==='snap'){EYE={day:j.day,n:j.n,t:j.t,src:j.src,ev:j.ev||[],live:1,_new:0};Q={t:j.t,q:j.q||{}};lastQ=Date.now();drawEye();return}
    if(j.k!=='u'||!EYE)return;
    if(j.day!==EYE.day){stopStream();return}
    EYE.t=j.t;EYE.live=1;Object.assign(Q.q,j.q||{});Q.t=j.t;
    if(j.ev&&j.ev.length){EYE.ev=EYE.ev.concat(j.ev);if(EYE.ev.length>2500)EYE.ev=EYE.ev.slice(-2500);EYE.n=j.n;EYE._new=j.ev.length;drawEye();wsDraw=Date.now()}
    else drawBreadth()};
  w.onclose=()=>{if(WS===w){WS=null;wsFail=Date.now()}if(EYE)EYE.live=0;
    if(EYE)LS.set('lvEye',{day:EYE.day,n:EYE.n,t:EYE.t,src:EYE.src,ev:EYE.ev});lastQ=0;drawBreadth()};
  w.onerror=()=>{try{w.close()}catch(e){}}}
let lastQ=0,lastN=0;
async function poll(){
  const eye=!!document.querySelector('[data-live=eye]'),news=!!document.querySelector('[data-live=news]');
  if(document.hidden||!eye||(WS&&!streaming()&&Date.now()-wsLast>15e3)){if(WS&&eye&&!document.hidden)wsFail=Date.now();stopStream();if(document.hidden)return}
  if(!eye&&!news)return;
  if(!streaming()){try{await loadEye()}catch(x){}
    if(Date.now()-lastQ>175e3){try{Q=await fetchLive('live_q.json');lastQ=Date.now()}catch(x){}}
    if(eye&&SRV)startStream()}
  if(news&&Date.now()-lastN>85e3){lastN=Date.now();try{await loadNews()}catch(x){}
    if(!MKT)try{MKT=await getJSON('data/news.json')}catch(x){}}
  drawEye();drawNews()}
function start(){if(timer)return;poll();timer=setInterval(poll,POLL);document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();else stopStream()})}
// ---------------- floating window (every page) + button
function openWin(){let w=document.getElementById('lvWin');if(w){w.remove();st.open=0;save();return}
  st.open=1;save();w=document.createElement('div');w.id='lvWin';w.className='lv-win';
  const W=Math.min(st.w||620,innerWidth-20),H=Math.min(st.h||520,innerHeight-20);
  w.style.width=W+'px';w.style.height=H+'px';w.style.left=Math.max(0,Math.min(st.x??(innerWidth-W-20),innerWidth-W))+'px';w.style.top=Math.max(0,Math.min(st.y??(innerHeight-H-20),innerHeight-60))+'px';
  const pane=st.wp||'eye';
  w.innerHTML=`<div class="lv-h"><span class="t"><i>LIVE</i>${L('Market Eye & News','માર્કેટ આઈ અને ન્યૂઝ')}</span>
    <button type="button" data-p="eye" class="${pane==='eye'?'on':''}">${L('Market Eye','માર્કેટ આઈ')}</button><button type="button" data-p="news" class="${pane==='news'?'on':''}">${L('News','ન્યૂઝ')}</button>
    <a href="live.html" title="${L('Open full page','આખું પેજ ખોલો')}">⤢</a><button type="button" data-x title="${L('Close','બંધ')}">✕</button></div><div class="lv-body" data-live="${pane}"></div>`;
  document.body.appendChild(w);const body=w.querySelector('.lv-body');(pane==='eye'?eyePane:newsPane)(body);
  w.querySelector('[data-x]').onclick=()=>{w.remove();st.open=0;save()};
  w.querySelectorAll('[data-p]').forEach(b=>b.onclick=()=>{st.wp=b.dataset.p;save();w.querySelectorAll('[data-p]').forEach(x=>x.classList.toggle('on',x===b));body.dataset.live=st.wp;(st.wp==='eye'?eyePane:newsPane)(body);lastN=0;poll()});
  const h=w.querySelector('.lv-h');let dx=0,dy=0,drag=false;
  h.addEventListener('pointerdown',e=>{if(e.target.closest('button,a'))return;drag=true;dx=e.clientX-w.offsetLeft;dy=e.clientY-w.offsetTop;h.setPointerCapture(e.pointerId)});
  h.addEventListener('pointermove',e=>{if(!drag)return;w.style.left=Math.max(0,Math.min(innerWidth-80,e.clientX-dx))+'px';w.style.top=Math.max(0,Math.min(innerHeight-40,e.clientY-dy))+'px'});
  h.addEventListener('pointerup',()=>{if(!drag)return;drag=false;st.x=w.offsetLeft;st.y=w.offsetTop;save()});
  new ResizeObserver(()=>{if(w.offsetWidth>100){st.w=w.offsetWidth;st.h=w.offsetHeight;save()}}).observe(w);
  start()}
// ---------------- flash: important F&O news pops up on every page (only the small 5-minute news file is
// read, every 90 s while the tab is visible in market hours, every 10 min after)
const FLASH_KEY='lvFlashSeen';
function flashWorthy(x){if(!x.fo||x.z||!x.s)return false;if((LS.get(CRIT_KEY)||[]).includes(x.id)||document.querySelector(`#lvCrit [data-id="${CSS.escape(x.id)}"]`))return false;const m=impact(x);return m.v!==0||['res','ord','deal','blk'].includes(x.c)}
function showFlash(x){if(st.flash===false)return;let box=document.getElementById('lvFlash');
  if(!box){box=document.createElement('div');box.id='lvFlash';document.body.appendChild(box)}
  const m=impact(x),el=document.createElement('div');el.className='lvf'+(m.v>0?' pos':m.v<0?' neg':'');
  el.innerHTML=`<div class="t">⚡ <b>${esc(x.s)}</b>${imTag(m)}<span>${L(...(CAT[x.c]||CAT.oth))}</span><button class="x" type="button" title="${L('Close','બંધ')}">✕</button></div>
    <div class="h">${esc(x.h.slice(0,180))}</div>${m.sec.length?`<div class="sx">${L('Sector','સેક્ટર')}: ${esc(m.sec.join(', '))}${m.peers.length?' · '+L('may also move','આ પણ હાલી શકે')+': '+m.peers.slice(0,4).map(esc).join(', '):''}</div>`:''}`;
  el.querySelector('.x').onclick=e=>{e.stopPropagation();el.remove()};
  el.onclick=()=>{el.remove();st.wp='news';save();if(!document.getElementById('lvWin')&&PAGE!=='live')openWin()};
  box.prepend(el);while(box.children.length>3)box.lastChild.remove();setTimeout(()=>el.remove(),20e3)}
// ---------------- critical news (split, bonus, buyback, merger ...): its own small file, a pop-up that
// stays until the member presses OK, also for today's ones that came while the site was closed
const CRIT_KEY='lvCritSeen';
const CK={split:['Stock split','સ્ટોક સ્પ્લિટ'],bonus:['Bonus','બોનસ'],buyback:['Buyback','બાયબેક'],demerger:['Demerger','ડીમર્જર'],merger:['Merger','મર્જર'],
  offer:['Open offer / Delisting','ઓપન ઓફર / ડીલિસ્ટિંગ'],rights:['Rights issue','રાઇટ્સ ઇશ્યૂ'],fraud:['Fraud / Default','ફ્રોડ / ડિફોલ્ટ'],auditor:['Auditor quits','ઓડિટર રાજીનામું']};
function showCrit(x,s){let box=document.getElementById('lvCrit');
  if(!box){box=document.createElement('div');box.id='lvCrit';document.body.appendChild(box)}
  if(box.querySelector(`[data-id="${CSS.escape(x.id)}"]`))return;
  const m=impact(x),el=document.createElement('div');el.className='lvc';el.dataset.id=x.id;
  el.innerHTML=`<div class="t">⚠ ${L('Critical news','ક્રિટિકલ ન્યૂઝ')} <b>${esc(x.s)}</b>${String(x.k||'').split('+').map(k=>`<span class="k">${L(...(CK[k]||['Critical','ક્રિટિકલ']))}</span>`).join('')}<span class="tm">${esc((x.t||'').slice(11,16))}</span></div>
    <div class="h">${x.u?`<a href="${esc(x.u)}" target="_blank" rel="noopener">${esc(x.h.slice(0,220))}</a>`:esc(x.h.slice(0,220))}</div>${m.sec.length?`<div class="sx">${L('Sector','સેક્ટર')}: ${esc(m.sec.join(', '))}${m.peers.length?' · '+L('may also move','આ પણ હાલી શકે')+': '+m.peers.slice(0,4).map(esc).join(', '):''}</div>`:''}
    <div class="b"><button type="button" class="nw">${L('All news','બધા ન્યૂઝ')}</button><button type="button" class="ok">${L('OK, seen','ઓકે, જોયું')}</button></div>`;
  const done=()=>{el.remove();const v=new Set(LS.get(CRIT_KEY)||[]);v.add(x.id);LS.set(CRIT_KEY,[...v].slice(-300))};
  el.querySelector('.ok').onclick=done;
  el.querySelector('.nw').onclick=()=>{done();st.wp='news';save();if(!document.getElementById('lvWin')&&PAGE!=='live')openWin()};
  box.append(el)}
let critAt=0;
async function critPoll(){if(document.hidden)return;
  const t=istNow(),m=t.getHours()*60+t.getMinutes(),mkt=t.getDay()>0&&t.getDay()<6&&m>=540&&m<=960;
  if(Date.now()-critAt<(mkt?85e3:6e5))return;critAt=Date.now();
  let d;try{d=await fetchLive('live_crit.json')}catch(e){return}
  const day=`${t.getFullYear()}-${String(t.getMonth()+1).padStart(2,'0')}-${String(t.getDate()).padStart(2,'0')}`;
  const s=new Set(LS.get(CRIT_KEY)||[]);
  (d.items||[]).filter(x=>!s.has(x.id)&&(x.t||'').slice(0,10)===day).slice(0,6).forEach(x=>showCrit(x,s))}
let flashAt=0;
async function flashPoll(){if(document.hidden||st.flash===false)return;
  const t=istNow(),m=t.getHours()*60+t.getMinutes(),mkt=t.getDay()>0&&t.getDay()<6&&m>=540&&m<=960;
  if(Date.now()-flashAt<(mkt?85e3:6e5))return;flashAt=Date.now();
  let d;try{d=await fetchLive('live_news_d.json')}catch(e){return}
  const seen=LS.get(FLASH_KEY),first=!seen,s=new Set(seen||[]);
  const fresh=d.items.filter(x=>!s.has(x.id)).reverse();
  fresh.forEach(x=>{s.add(x.id);if(!first&&flashWorthy(x))showFlash(x)});
  LS.set(FLASH_KEY,[...s].slice(-400))}
window.LIVE={eyePane,newsPane,start,openWin};
ready.then(()=>{
  if(PAGE==='live'){document.querySelectorAll('[data-live=eye]').forEach(eyePane);document.querySelectorAll('[data-live=news]').forEach(newsPane);start();return}
  if(['learn','admin','profile'].includes(PAGE))return;
  const b=document.createElement('button');b.id='lvBtn';b.type='button';b.title=L('Live Market Eye (new highs / lows) and company news','લાઇવ માર્કેટ આઈ (નવા હાઈ / લો) અને કંપની ન્યૂઝ');
  b.innerHTML='<span class="dot"></span>LIVE';b.onclick=openWin;document.body.appendChild(b);
  if(st.open)openWin()});
ready.then(()=>{if(['learn','admin','profile'].includes(PAGE))return;const poll=async()=>{await critPoll();flashPoll()};setTimeout(poll,4e3);setInterval(poll,15e3);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll()})});
})();
