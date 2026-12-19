// Excel-style sheet page (VOL / JODI / MOVEMENT): one row per script, one column per date, like the Excel.
// The page sets window.GRID = {k:'vol'|'jodi'|'move', xl:'VOL_Sheet.xlsx'} before loading this file.
(function(){
const G=window.GRID,cache={};let idx=null,year=null;
async function year_(y){if(!cache[y])cache[y]=await getJSON('data/grid/'+G.k+'_'+y+'.json');return cache[y]}
function heat(v,avg){if(v==null||!avg)return '';const r=v/avg;
  return r>=1.3?' class="q4"':r>=1.12?' class="q3"':r<=0.75?' class="q1"':r<=0.88?' class="q2"':''}
async function draw(){
  const d=await year_(year),q=$('q').value.trim().toUpperCase(),sec=$('sec').value,live=$('live').checked;
  const lv=new Set(idx.live);
  const rows=d.rows.filter(r=>(!q||r[0].includes(q))&&(!sec||r[1]===sec)&&(!live||lv.has(r[0])));
  const dd=d.dates,sh=idx.sumh;
  let h='<thead><tr><th class="l">'+L('Script','સ્ક્રિપ્ટ')+'</th><th class="l">'+L('Sector','સેક્ટર')+'</th>'+sh.map(x=>'<th class="sm">'+x+'</th>').join('')+
    dd.map((x,i)=>'<th'+(i===dd.length-1?' class="lastc"':'')+'>'+x.slice(8,10)+'-'+x.slice(5,7)+'<br><span class="mute">'+x.slice(2,4)+'</span></th>').join('')+'</tr></thead><tbody>';
  for(const r of rows){const s=idx.sum[r[0]]||[],xs=r[2].filter(v=>v!=null),avg=xs.length?xs.reduce((a,b)=>a+b,0)/xs.length:null;   // colour vs the script's average in this year
    h+='<tr><td class="l"><b>'+r[0]+'</b></td><td class="l mute">'+(r[1]||'')+'</td>'+s.map(v=>'<td class="sm">'+f(v)+'</td>').join('')+
      r[2].map(v=>'<td'+heat(v,avg)+'>'+f(v)+'</td>').join('')+'</tr>'}
  $('t').innerHTML=h+'</tbody>';
  $('cnt').textContent=rows.length+L(' scripts · ',' સ્ક્રિપ્ટ · ')+dd.length+L(' days',' દિવસ');
  // freeze Script, Sector and the yellow columns (like Excel's freeze panes)
  const ths=$('t').querySelectorAll('thead th');let x=0,css='';
  for(let i=0;i<2+sh.length;i++){css+=`#t th:nth-child(${i+1}),#t td:nth-child(${i+1}){position:sticky;left:${x}px;z-index:2}#t thead th:nth-child(${i+1}){z-index:4}`;x+=ths[i].offsetWidth}
  $('frz').textContent=css+`#t th:nth-child(${2+sh.length}),#t td:nth-child(${2+sh.length}){box-shadow:3px 0 4px -2px rgba(0,0,0,.25)}`;
  const w=$('t').parentElement;w.scrollLeft=w.scrollWidth}   // latest date on the right, like the Excel
getJSON('data/grid/'+G.k+'.json').then(async i=>{idx=i;year=i.years.at(-1);
  $('upd').textContent=dmy(i.from)+' → '+dmy(i.to)+' · '+L('Updated ','અપડેટ ')+dmy(i.upd)+' '+(i.upd||'').slice(11);
  $('yr').innerHTML=i.years.slice().reverse().map(y=>'<option>'+y+'</option>').join('');
  const d=await year_(year),secs=[...new Set(Object.values(d.rows).map(r=>r[1]).filter(Boolean))].sort();
  $('sec').innerHTML='<option value="">'+L('All sectors','બધા સેક્ટર')+'</option>'+secs.map(s=>'<option>'+s+'</option>').join('');
  draw()}).catch(()=>{$('upd').textContent=L('Sheet not made yet. It is made after the next run.','શીટ હજુ બની નથી. આગલા રન પછી બનશે.')});
$('yr').onchange=()=>{year=$('yr').value;draw()};
$('q').oninput=$('sec').onchange=$('live').onchange=draw;
$('dl').onclick=async()=>{const d=await year_(year);
  saveCSV(G.k+'_'+year+'.csv',[['Script','Sector',...idx.sumh,...d.dates]].concat(d.rows.map(r=>[r[0],r[1],...(idx.sum[r[0]]||[]),...r[2]])))};
$('xl').onclick=async()=>{if(!CANDL)return;const b=$('xl'),t=b.textContent;b.disabled=true;b.textContent=L('Downloading…','ડાઉનલોડ થાય છે…');
  try{await ready;let blob;
    if(!SB){const r=await fetch('data/sheets/'+G.xl+'?v='+Date.now());if(!r.ok)throw 0;blob=await r.blob()}
    else{const {data,error}=await SB.storage.from('data').download('sheets/'+G.xl,{},{v:Date.now()});if(error)throw error;blob=data}
    const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=G.xl;a.click()}
  catch(e){alert(L('File not ready yet.','ફાઇલ હજુ તૈયાર નથી.'))}
  b.disabled=false;b.textContent=t};
})();
