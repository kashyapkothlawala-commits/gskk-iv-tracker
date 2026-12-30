// Excel-style sheet page (VOL / JODI / MOVEMENT): one row per script, one column per date, like the Excel.
// The page sets window.GRID = {k:'vol'|'jodi'|'move', xl:'VOL_Sheet.xlsx'} before loading this file.
// GRID.days = 60: the viewer can choose over how many days Avg / Min / Max are taken (60 = as made by build_grids.py).
(function(){
const G=window.GRID,cache={};let idx=null,year=null,SEG={};
// same segments and views as the IV dashboard: sector-wise (indices first, peers side by side), group-wise, plain list
const VIEWS=[['sec',L('Sector-wise','સેક્ટર પ્રમાણે')],['grp',L('Group-wise (Adani, Tata…)','ગ્રુપ પ્રમાણે (અદાણી, ટાટા…)')],['list',L('Plain list (A–Z)','સાદું લિસ્ટ (A–Z)')]];
let view=['sec','grp','list'].includes(localStorage.ivview)?localStorage.ivview:'sec';
const segOf=r=>SEG[r[0]]?.g||r[1]||L('OTHER','અન્ય'),ordOf=r=>SEG[r[0]]?.o??9999,grpOf=r=>SEG[r[0]]?.b||'';
document.head.insertAdjacentHTML('beforeend',`<style>
#t tr.secrow td{position:static!important;background:color-mix(in srgb,var(--acc) 13%,var(--card))!important;color:var(--acc);font-weight:800;font-size:13px;letter-spacing:.04em;padding:6px 12px;text-align:left;box-shadow:none!important}
#t tr.secrow td span{position:sticky;left:12px;display:inline-block}
#t td.rs{outline:2.5px solid #9333ea;outline-offset:-3px;font-weight:800;background-image:linear-gradient(color-mix(in srgb,#9333ea 22%,transparent),color-mix(in srgb,#9333ea 22%,transparent))}
#t td.rs:empty::after{content:'R';color:#9333ea;font-size:10px}#t tr.secrow td small{color:var(--mute);font-weight:600;letter-spacing:0;margin-left:8px}</style>`);
// column sort: click a heading for ascending, again for descending, a third time back to the normal order.
// Sorted rows are one plain list (no segment headings); empty cells always go to the bottom.
let SK=null,SD=1;
document.head.insertAdjacentHTML('beforeend','<style>#t thead th[data-c]{cursor:pointer;user-select:none}#t thead th[data-c]:hover{color:var(--acc)}#t thead th.srt{color:var(--acc)}</style>');
const RS=new WeakMap(),rset=r=>{let x=RS.get(r);if(!x)RS.set(r,x=new Set(r[3]||[]));return x};   // result-day columns of a script
async function year_(y){if(cache[y])return cache[y];
  if(y==='ALL'){   // every year side by side (oldest on the left), one row per script; result-day columns shifted along
    const ys=await Promise.all(idx.years.map(year_)),dates=[],at={},rows=[];
    ys.forEach(d=>{const o=dates.length;dates.push(...d.dates);d.rows.forEach(r=>{let x=at[r[0]];if(!x){x=at[r[0]]=[r[0],r[1],[],[]];rows.push(x)}x[1]=r[1]||x[1];
      while(x[2].length<o)x[2].push(null);r[2].forEach((v,i)=>x[2][o+i]=v);(r[3]||[]).forEach(i=>x[3].push(o+i))})});
    rows.forEach(x=>{while(x[2].length<dates.length)x[2].push(null)});
    return cache.ALL={dates,rows}}
  return cache[y]=await getJSON('data/grid/'+G.k+'_'+y+'.json')}
// Avg / Min / Max over the viewer's own number of days: the last N values of each script, the same way as
// summary() in build_grids.py. Older years are fetched only while some script still needs more values.
const DEF=G.days||0,PRE=[5,10,20,30,60,90,120,252],MAXD=3000,DK=G.k+'days',okN=n=>Number.isInteger(n)&&n>=1&&n<=MAXD;
let N=DEF&&okN(+localStorage[DK])?+localStorage[DK]:DEF,SUM={},SUMH=[],drawNo=0;
const SC={};
const heads=n=>n===DEF?idx.sumh:idx.sumh.map(h=>h.replace(/^(Avg|Min|Max) \d+$/,'$1 '+(n===252?'1Y':n)));
async function sums(n,live){
  if(n===DEF)return idx.sum;
  const key=n+live;if(SC[key])return SC[key];
  const lv=new Set(idx.live),acc={};
  Object.keys(idx.sum).forEach(s=>{if(live==='all'||lv.has(s)===(live==='now'))acc[s]=[]});
  const short=()=>Object.keys(acc).some(s=>acc[s].length<Math.min(n,idx.cnt?.[s]??n));
  let got=0;
  for(const y of idx.years.slice().reverse()){if(!short())break;
    if(got>=n)idx.years.forEach(x=>year_(x).catch(()=>{}));   // only a script that came back to F&O is short now: fetch the rest together
    got+=(await year_(y)).dates.length;
    (await year_(y)).rows.forEach(r=>{const a=acc[r[0]];if(a)for(let i=r[2].length-1;i>=0&&a.length<n;i--)if(r[2][i]!=null)a.push(r[2][i])})}
  const out={};
  for(const s in acc){const a=acc[s];out[s]=idx.sumh.map((h,i)=>{const fn=h.slice(0,4);
    return !/^(Avg|Min|Max) $/.test(fn)?idx.sum[s][i]:!a.length?null:fn==='Avg '?a.reduce((x,y)=>x+y,0)/a.length:fn==='Min '?Math.min(...a):Math.max(...a)})}
  return SC[key]=out}
function heat(v,avg,rs){const r=v==null||!avg?1:v/avg,q=r>=1.3?'q4':r>=1.12?'q3':r<=0.75?'q1':r<=0.88?'q2':'';
  if(rs)return ' class="rs '+q+'" title="'+L('Result day','રિઝલ્ટનો દિવસ')+'"';return q?' class="'+q+'"':''}
async function draw(){
  const no=++drawNo,n=N,lv0=$('live').value,[d,sm]=await Promise.all([year_(year),sums(n,lv0)]);
  if(no!==drawNo)return;   // a newer choice was made while the data was on its way
  SUM=sm;SUMH=heads(n);const q=$('q').value.trim().toUpperCase(),sec=$('sec').value,live=$('live').value;
  const lv=new Set(idx.live);
  const rows=d.rows.filter(r=>(!q||r[0].includes(q))&&(!sec||segOf(r)===sec)&&(live==='all'||lv.has(r[0])===(live==='now')));
  // order: segment (set order) then peers; group-wise: business groups first (bigger on top), then the rest by segment
  const so={};d.rows.forEach(r=>so[segOf(r)]=Math.min(so[segOf(r)]??1e9,ordOf(r)));
  const gsz={};d.rows.forEach(r=>{const g=grpOf(r);if(g)gsz[g]=(gsz[g]||0)+1});
  const key=r=>view==='grp'&&grpOf(r)?grpOf(r):segOf(r),rank=r=>view==='grp'&&grpOf(r)?-gsz[grpOf(r)]:1e6+so[segOf(r)];
  const dd0=d.dates;
  if(SK&&SK.startsWith('d:')&&!dd0.includes(SK.slice(2)))SK=null;   // that date is not in this year
  const val=r=>{if(SK==='s')return r[0];if(SK==='g')return segOf(r);
    if(SK[0]==='m'){const v=(SUM[r[0]]||[])[+SK.slice(1)];return v==null||v===''?null:+v}
    const v=r[2][dd0.indexOf(SK.slice(2))];return v==null?null:+v};
  if(SK){rows.sort((a,b)=>{const x=val(a),y=val(b);if(x==null||y==null)return x==null&&y==null?0:x==null?1:-1;
    return (x<y?-1:x>y?1:0)*SD||(a[0]<b[0]?-1:1)})}
  else if(view==='list')rows.sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:0);
  else rows.sort((a,b)=>rank(a)-rank(b)||(key(a)<key(b)?-1:key(a)>key(b)?1:0)||ordOf(a)-ordOf(b)||(a[0]<b[0]?-1:1));
  const cnt={};rows.forEach(r=>cnt[key(r)]=(cnt[key(r)]||0)+1);let last=null;
  const dd=d.dates,sh=SUMH,ncol=2+sh.length+dd.length;
  const ar=c=>c===SK?(SD>0?' ▲':' ▼'):'',th=(c,cls,txt)=>'<th data-c="'+c+'" class="'+cls+(c===SK?' srt':'')+'" title="'+L('Click to sort','ક્રમ માટે ક્લિક કરો')+'">'+txt+ar(c)+'</th>';
  let h='<thead><tr>'+th('s','l',L('Script','સ્ક્રિપ્ટ'))+th('g','l',L('Segment','સેગમેન્ટ'))+sh.map((x,i)=>th('m'+i,'sm',x)).join('')+
    dd.map((x,i)=>th('d:'+x,i===dd.length-1?'lastc':'',x.slice(8,10)+'-'+x.slice(5,7)+'<br><span class="mute">'+x.slice(2,4)+'</span>')).join('')+'</tr></thead><tbody>';
  // one HTML piece per script (with its segment heading); the first ones show at once, the rest follow right after
  const pieces=rows.map(r=>{let p='';const s=SUM[r[0]]||[],xs=r[2].filter(v=>v!=null),avg=xs.length?xs.reduce((a,b)=>a+b,0)/xs.length:null;   // colour vs the script's average in this year
    const k=key(r);if(view!=='list'&&!SK&&k!==last)p+='<tr class="secrow"><td colspan="'+ncol+'"><span>'+k+'<small>'+cnt[k]+L(' scripts',' સ્ક્રિપ્ટ')+'</small></span></td></tr>';last=k;
    return {r,s,avg,p}});
  // historical view: the last date with data under the name; a click on the name goes to that date
  const upto=r=>{if(live!=='old')return '><b>'+r[0]+'</b>';let i=r[2].length-1;while(i>=0&&r[2][i]==null)i--;
    return i<0?'><b>'+r[0]+'</b>':' data-to="'+i+'" style="cursor:pointer" title="'+L('Click: go to its last date','ક્લિક: તેની છેલ્લી તારીખ પર જાઓ')+'"><b>'+r[0]+'</b><br><small class="mute">'+L('till ','')+dmy(dd[i])+L('',' સુધી')+'</small>'};
  const piece=({r,s,avg,p})=>p+'<tr><td class="l"'+upto(r)+'</td><td class="l mute">'+segOf(r)+'</td>'+s.map(v=>'<td class="sm">'+f(v)+'</td>').join('')+
      r[2].map((v,i)=>'<td'+heat(v,avg,rset(r).has(i))+'>'+f(v)+'</td>').join('')+'</tr>';
  const FIRST=40;
  $('t').innerHTML=h+pieces.slice(0,FIRST).map(piece).join('')+'</tbody>';
  $('cnt').textContent=rows.length+L(' scripts · ',' સ્ક્રિપ્ટ · ')+dd.length+L(' days',' દિવસ');
  // freeze Script, Sector and the yellow columns (like Excel's freeze panes)
  const freeze=()=>{const ths=$('t').querySelectorAll('thead th');let x=0,css='';
    const nf=innerWidth<=700?1:2+sh.length;   // phone: only the script name, else the frozen columns fill the screen and hide the rest
    for(let i=0;i<nf;i++){css+=`#t th:nth-child(${i+1}),#t td:nth-child(${i+1}){position:sticky;left:${x}px;z-index:2}#t thead th:nth-child(${i+1}){z-index:4}`;x+=ths[i].offsetWidth}
    css+=`#t th:nth-child(${nf}),#t td:nth-child(${nf}){box-shadow:3px 0 4px -2px rgba(0,0,0,.25)}`;if($('frz').textContent!==css)$('frz').textContent=css};
  freeze();
  const w=$('t').parentElement;
  // historical scripts: up to the last date many of them have, not the newest dates, which are empty for most
  let endC=dd.length-1;if(live==='old'&&rows.length){const n=dd.map((_,i)=>rows.reduce((a,r)=>a+(r[2][i]!=null),0));while(endC>0&&n[endC]<rows.length/4)endC--}
  const toEnd=()=>{const c=$('t').querySelectorAll('thead th')[2+sh.length+endC];w.scrollLeft=endC===dd.length-1||!c?w.scrollWidth:c.offsetLeft+c.offsetWidth-w.clientWidth};
  toEnd();const setL=w.scrollLeft;   // latest date on the right, like the Excel
  // once all rows are in, keep the latest date in view (unless the user has already scrolled sideways)
  moreRows($('t'),pieces.slice(FIRST),piece,()=>{const keep=Math.abs(w.scrollLeft-setL)<2;freeze();if(keep)toEnd()},25)}
getJSON('data/grid/'+G.k+'.json').then(async i=>{idx=i;year=i.years.at(-1);
  $('upd').textContent=dmy(i.from)+' → '+dmy(i.to)+' · '+L('Updated ','અપડેટ ')+dmy(i.upd)+' '+(i.upd||'').slice(11);
  $('yr').innerHTML=i.years.slice().reverse().map(y=>'<option value="'+y+'">'+L('Year ','વર્ષ ')+y+'</option>').join('')+
    '<option value="ALL">'+L('All years ('+i.years[0]+' – '+i.years.at(-1)+')','બધા વર્ષ ('+i.years[0]+' – '+i.years.at(-1)+')')+'</option>';
  $('yr').title=L('Older years: pick one here (data from '+dmy(i.from)+')','જૂના વર્ષ: અહીંથી પસંદ કરો (ડેટા '+dmy(i.from)+' થી)');
  const [d,sm]=await Promise.all([year_(year),segMap()]);SEG=sm;
  // segment list in the same order as the IV dashboard, with how many scripts each has
  const so={},n={};d.rows.forEach(r=>{const g=segOf(r);so[g]=Math.min(so[g]??1e9,ordOf(r));n[g]=(n[g]||0)+1});
  $('sec').innerHTML='<option value="">'+L('All segments','બધા સેગમેન્ટ')+'</option>'+Object.keys(so).sort((a,b)=>so[a]-so[b]).map(s=>'<option value="'+s+'">'+s+' ('+n[s]+')</option>').join('');
  $('sec').insertAdjacentHTML('afterend','<select id="view" title="'+L('How to arrange the scripts','સ્ક્રિપ્ટ કેવી રીતે ગોઠવવી')+'">'+VIEWS.map(([v,t])=>'<option value="'+v+'"'+(v===view?' selected':'')+'>'+t+'</option>').join('')+'</select>');
  $('view').onchange=()=>{view=$('view').value;localStorage.ivview=view;draw()};
  if(DEF){   // choice of days for Avg / Min / Max: ready numbers, or the viewer's own
    $('view').insertAdjacentHTML('afterend','<label class="ndays" title="'+L('Avg / Min / Max are taken over this many last trading days','Avg / Min / Max આટલા છેલ્લા ટ્રેડિંગ દિવસ પરથી ગણાય')+'"><span>Avg / Min / Max</span><select id="nd">'+
      PRE.map(n=>'<option value="'+n+'">'+(n===252?L('1 year (252 days)','1 વર્ષ (252 દિવસ)'):n+L(' days',' દિવસ'))+'</option>').join('')+'<option value="own">'+L('My own days…','મારા દિવસ…')+
      '</option></select><input id="ndo" type="number" inputmode="numeric" min="1" max="'+MAXD+'" step="1" placeholder="'+L('Days','દિવસ')+'" aria-label="'+L('Number of days','કેટલા દિવસ')+'"></label>');
    const own=on=>{$('ndo').style.display=on?'':'none'};
    $('nd').value=PRE.includes(N)?N:'own';$('ndo').value=N;own(!PRE.includes(N));
    const setN=n=>{if(!okN(n)||n===N)return;const w=$('t').parentElement,sl=w.scrollLeft,old=N;N=n;
      draw().then(()=>{localStorage[DK]=N;const c=$('t').querySelectorAll('thead th');
        w.scrollLeft=innerWidth<=700?c[2].offsetLeft-c[0].offsetWidth:sl}).catch(()=>{if(N!==n)return;N=old;$('nd').value=PRE.includes(N)?N:'own';$('ndo').value=N;own(!PRE.includes(N));
        $('cnt').textContent=L('Older data could not be loaded. Please try again.','જૂનો ડેટા લોડ ન થયો. ફરી પ્રયત્ન કરો.')})};
    $('nd').onchange=()=>{const v=$('nd').value;own(v==='own');if(v==='own'){$('ndo').value=N;$('ndo').focus();$('ndo').select()}else setN(+v)};
    let nT=0;$('ndo').oninput=()=>{clearTimeout(nT);const ok=okN(+$('ndo').value);$('ndo').classList.toggle('bad',!ok);if(ok)nT=setTimeout(()=>setN(+$('ndo').value),400)};
  }
  return draw()}).catch(()=>{$('upd').textContent=L('Sheet not made yet. It is made after the next run.','શીટ હજુ બની નથી. આગલા રન પછી બનશે.')});
$('yr').onchange=()=>{year=$('yr').value;draw()};
$('t').addEventListener('click',e=>{const c=e.target.closest('td[data-to]');if(!c)return;
  const h=$('t').querySelectorAll('thead th')[2+SUMH.length+ +c.dataset.to],w=$('t').parentElement;if(h)w.scrollLeft=h.offsetLeft+h.offsetWidth-w.clientWidth});
$('t').addEventListener('click',e=>{const t=e.target.closest('thead th[data-c]');if(!t)return;const c=t.dataset.c;
  if(c!==SK){SK=c;SD=c==='s'||c==='g'?1:-1}else if(SD===-1&&!(c==='s'||c==='g')){SD=1}else if(SD===1&&(c==='s'||c==='g')){SD=-1}else SK=null;
  const w=$('t').parentElement,sl=w.scrollLeft;draw().then(()=>{w.scrollLeft=sl})});
let qT=0;$('q').oninput=()=>{clearTimeout(qT);qT=setTimeout(draw,150)};   // wait for a short pause in typing, so each key press stays instant
$('sec').onchange=draw;
// historical scripts have no data in the newest year(s): show every year side by side; back to the newest year for the others
$('live').onchange=()=>{const y=$('live').value==='old'?'ALL':year==='ALL'?idx.years.at(-1):year;if(y!==year){year=y;$('yr').value=y}draw()};
$('dl').onclick=async()=>{const [d,sm]=await Promise.all([year_(year),sums(N,'all')]);   // CSV of the year shown (or of every year), with the chosen days
  saveCSV(G.k+'_'+year+'.csv',[['Script','Segment',...heads(N),...d.dates,'Result days']].concat(d.rows.map(r=>[r[0],segOf(r),...(sm[r[0]]||[]).map(v=>v==null?v:+(+v).toFixed(2)),...r[2],(r[3]||[]).map(i=>d.dates[i]).join(' ')])))};
$('xl').onclick=async()=>{if(!CANDL)return;const b=$('xl'),t=b.textContent;b.disabled=true;b.textContent=L('Downloading…','ડાઉનલોડ થાય છે…');
  try{await ready;let blob;
    if(!SB){const r=await fetch('data/sheets/'+G.xl+'?v='+Date.now());if(!r.ok)throw 0;blob=await r.blob()}
    else{const {data,error}=await SB.storage.from('data').download('sheets/'+G.xl,{cacheNonce:Date.now()});if(error)throw error;blob=data}
    const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=G.xl;a.click()}
  catch(e){alert(L('File not ready yet.','ફાઇલ હજુ તૈયાર નથી.'))}
  b.disabled=false;b.textContent=t};
})();
