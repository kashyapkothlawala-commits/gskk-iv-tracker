// Shared helpers for all pages
// ---- layout: sidebar navigation + light/dark theme
(function(){
  const ICON={index:'<path d="M3 17l5-6 4 4 7-9"/><path d="M3 21h18"/>',movement:'<path d="M6 4v16M12 7v10M18 3v18"/>',
    results:'<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',scanner:'<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    admin:'<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4.5-6 8-6s7 2 8 6"/>'};
  const NAMES={index:'IV Dashboard',movement:'Movement',results:'Results',scanner:'Option Scanner',admin:'Admin'};
  const page=(location.pathname.split('/').pop()||'index.html').replace('.html','')||'index';
  const side=document.createElement('aside');side.className='side';
  side.innerHTML='<div class="brand"><i>VE</i><div>GSKK VolEdge<small>NSE F&amp;O volatility</small></div></div>'+
    ['index','movement','results','scanner'].map(p=>`<a class="nl${p===page?' on':''}" href="${p}.html"><svg viewBox="0 0 24 24">${ICON[p]}</svg>${NAMES[p]}</a>`).join('')+
    '<a class="nl adm" href="admin.html" style="display:none"><svg viewBox="0 0 24 24">'+ICON.admin+'</svg>Admin</a>'+
    '<div class="grow"></div><div class="foot"><div id="who"></div><button id="themeBtn"></button></div>';
  document.body.prepend(side);document.body.classList.add('app');
  if(page==='admin')side.querySelector('.adm').style.display='flex',side.querySelector('.adm').classList.add('on');
  const h=document.querySelector('header');
  if(h){const b=document.createElement('button');b.className='menu';b.textContent='☰';b.onclick=()=>document.body.classList.toggle('navopen');h.prepend(b)}
  document.addEventListener('click',e=>{if(document.body.classList.contains('navopen')&&!e.target.closest('.side,.menu'))document.body.classList.remove('navopen')});
  const tb=side.querySelector('#themeBtn');
  const setT=t=>{document.documentElement.dataset.theme=t;localStorage.vt=t;tb.textContent=t==='dark'?'☀  Light theme':'☾  Dark theme'};
  setT(localStorage.vt||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
  tb.onclick=()=>{setT(document.documentElement.dataset.theme==='dark'?'light':'dark');if(window.onTheme)window.onTheme()};
})();
const $=id=>document.getElementById(id);
const f=v=>v==null||v===''?'':(+v).toFixed(2).replace(/\.?0+$/,'');
const dmy=d=>d?d.slice(0,10).split('-').reverse().join('-'):'';
const sgn=v=>v==null?'':`<span class="${v>0?'up':v<0?'down':'mute'}">${v>0?'+':''}${f(v)}</span>`;
const safe=s=>s.replace(/[^A-Z0-9_-]/g,'_');
// ---- login gate (Supabase). Without config, data is read from the public folder.
const CFG=window.VOLEDGE||{};
const SB=(CFG.SUPABASE_URL&&window.supabase)?window.supabase.createClient(CFG.SUPABASE_URL,CFG.SUPABASE_KEY):null;
let ACCESS=null;
const ready=SB?gate():Promise.resolve();
async function getJSON(u){await ready;
  if(!SB)return fetch(u+(u.includes('?')?'&':'?')+'v='+Date.now()).then(r=>{if(!r.ok)throw new Error(u);return r.json()});
  const {data,error}=await SB.storage.from('data').download(u.replace(/^data\//,''),{},{v:Date.now()});
  if(error)throw error;return JSON.parse(await data.text())}
function gateUI(html){let el=document.getElementById('gate');
  if(!el){el=document.createElement('div');el.id='gate';document.body.appendChild(el)}
  el.innerHTML='<div class="gbox"><h2>GSKK VolEdge</h2>'+html+'</div>';return el}
async function gate(){
  const st=document.createElement('style');st.textContent=`#gate{position:fixed;inset:0;background:var(--bg);z-index:50;display:flex;align-items:center;justify-content:center}
  .gbox{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;width:min(380px,92vw);display:grid;gap:10px}
  .gbox h2{margin:0 0 4px}.gbox input{width:100%}.gbox .err{color:var(--down);font-size:13px;min-height:1em}`;document.head.appendChild(st);
  for(;;){
    const {data:{session}}=await SB.auth.getSession();
    if(session){
      const {data}=await SB.rpc('my_access');const a=data&&data[0];ACCESS=a;
      if(a&&a.ok){document.getElementById('gate')?.remove();addUserBar(a);return}
      await new Promise(res=>{const el=gateUI(`<div>Login: <b>${session.user.email}</b></div>
        <div>${a&&a.plan&&a.expires_on?'Tamaro plan '+dmy(a.expires_on)+' e puro thayo chhe.':'Tamne haju access malyo nathi.'}</div>
        <div class="sub">Access mate admin no sampark karo${CFG.CONTACT?': '+CFG.CONTACT:''}. Access malya pachhi page refresh karo.</div>
        <button id="gRe">Fari check karo</button><button id="gOut">Logout</button>`);
        el.querySelector('#gRe').onclick=res;el.querySelector('#gOut').onclick=()=>SB.auth.signOut().then(res)});
      continue}
    await new Promise(res=>{let mode='in';
      const draw=()=>{const el=gateUI(`<div class="sub">${mode==='in'?'Login karo':mode==='up'?'Navu account banavo':'Password bhuli gaya?'}</div>
        <input id="gE" type="email" placeholder="Email" autocomplete="email">
        ${mode!=='reset'?'<input id="gP" type="password" placeholder="Password (8+ akshar)" autocomplete="'+(mode==='in'?'current':'new')+'-password">':''}
        <button id="gGo" class="on">${mode==='in'?'Login':mode==='up'?'Account banavo':'Reset link mokalo'}</button><div class="err" id="gErr"></div>
        <div class="sub">${mode!=='in'?'<a href="#" data-m="in">Login</a> · ':''}${mode!=='up'?'<a href="#" data-m="up">Navu account</a> · ':''}${mode!=='reset'?'<a href="#" data-m="reset">Password bhuli gaya</a>':''}</div>`);
        el.querySelectorAll('[data-m]').forEach(a=>a.onclick=e=>{e.preventDefault();mode=a.dataset.m;draw()});
        el.querySelector('#gGo').onclick=async()=>{const email=el.querySelector('#gE').value.trim(),pw=el.querySelector('#gP')?.value;let r;
          if(mode==='in')r=await SB.auth.signInWithPassword({email,password:pw});
          else if(mode==='up')r=await SB.auth.signUp({email,password:pw});
          else r=await SB.auth.resetPasswordForEmail(email,{redirectTo:location.origin+location.pathname});
          if(r.error){el.querySelector('#gErr').textContent=r.error.message;return}
          if(mode==='reset'){el.querySelector('#gErr').textContent='Email check karo.';return}
          if(mode==='up'&&!r.data.session){el.querySelector('#gErr').textContent='Email ma aavel link thi account confirm karo, pachhi login karo.';return}
          res()}};
      draw()});
  }}
function addUserBar(a){const w=document.getElementById('who');if(!w)return;
  const left=a.expires_on?Math.round((new Date(a.expires_on)-new Date())/864e5):null;
  w.innerHTML='<div style="color:var(--ink);font-weight:600;overflow:hidden;text-overflow:ellipsis">'+a.email+'</div>'+a.plan.toUpperCase()+
    (a.expires_on?' · '+dmy(a.expires_on)+' sudhi'+(left!=null&&left<=5?' <b class="down">('+left+' divas baaki)</b>':''):'')+' · <a href="#" id="logout">Logout</a>';
  if(a.plan==='admin')document.querySelector('.side .adm').style.display='flex';
  w.querySelector('#logout').onclick=e=>{e.preventDefault();SB.auth.signOut().then(()=>location.reload())}}
// password reset link lands here: let the user set a new password
if(SB)SB.auth.onAuthStateChange(async(ev)=>{if(ev==='PASSWORD_RECOVERY'){const pw=prompt('Navo password (8+ akshar)');if(pw)await SB.auth.updateUser({password:pw});location.hash=''}});
function saveCSV(name,rows){const t=rows.map(r=>r.map(v=>v==null?'':(''+v).includes(',')?`"${v}"`:v).join(',')).join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t],{type:'text/csv'}));a.download=name;a.click()}
// sortable table: cols=[[key,label,renderFn?,cls?]], rows=array of objects
function table(el,cols,rows,opts={}){
  let key=opts.sort||cols[0][0],dir=opts.dir||1;
  const draw=()=>{
    const list=[...rows].sort((a,b)=>{const x=a[key],y=b[key];
      if(x==null||x==='')return 1;if(y==null||y==='')return -1;return (x>y?1:x<y?-1:0)*dir});
    el.innerHTML='<thead><tr>'+cols.map(([k,l,,c,tip])=>`<th data-k="${k}" class="${c||''}"${tip?` title="${tip}" style="cursor:help"`:''}>${l}${tip?' <span class="mute" style="font-size:10px">ⓘ</span>':''}</th>`).join('')+'</tr></thead><tbody>'+
      list.map(r=>`<tr data-s="${r.s||''}">`+cols.map(([k,,fn,c])=>`<td class="${c||''}">${fn?fn(r[k],r):r[k]??''}</td>`).join('')+'</tr>').join('')+'</tbody>';
  };
  el.onclick=e=>{const th=e.target.closest('th');if(th){const k=th.dataset.k;dir=key===k?-dir:-1;key=k;draw();return}
    const tr=e.target.closest('tbody tr');if(tr&&opts.click)opts.click(tr.dataset.s)};
  draw();return {set(r){rows=r;draw()}};
}
// tiny bar chart (SVG) for {label:value}
function bars(svg,obj,opts={}){
  const ks=Object.keys(obj);if(!ks.length){svg.style.height='30px';svg.innerHTML='<text x="10" y="20" font-size="12" fill="gray">Haju data ochho chhe</text>';return}
  const W=svg.clientWidth||400,H=opts.h||160,L=46,B=18,T=8,vals=ks.map(k=>obj[k]);
  const up=Math.max(0,...vals),dn=Math.max(0,...vals.map(v=>-v)),tot=(up+dn)||0.01,bw=(W-L-4)/ks.length,y0=T+(H-T-B)*up/tot;
  let g=`<line x1="${L}" x2="${W}" y1="${y0}" y2="${y0}" stroke="gray" stroke-width=".5"/>`;
  const u=opts.unit||'';
  ks.forEach((k,i)=>{const v=obj[k],h=Math.abs(v)/tot*(H-T-B),x=L+i*bw+1;
    g+=`<rect x="${x}" y="${v>=0?y0-h:y0}" width="${Math.max(1,bw-2)}" height="${h}" fill="${v>=0?'var(--up)':'var(--down)'}"><title>${opts.lab?k.split('-').reverse().join('-'):k}: ${f(Math.abs(v))}${u}${opts.greenUp?(v>=0?' (bhav vadhyo)':' (bhav ghatyo)'):''}</title></rect>`;
    const step=Math.ceil(ks.length/16);if(i%step==0)g+=`<text x="${x+bw/2}" y="${H-4}" font-size="10" text-anchor="middle" fill="gray">${opts.lab?opts.lab(k):k}</text>`});
  g+=(up?`<text x="${L-4}" y="${T+8}" font-size="10" text-anchor="end" fill="gray">▲${up.toFixed(1)}${u}</text>`:'')+`<text x="${L-4}" y="${y0+3}" font-size="10" text-anchor="end" fill="gray">0</text>`+(dn?`<text x="${L-4}" y="${H-B}" font-size="10" text-anchor="end" fill="gray">▼${dn.toFixed(1)}${u}</text>`:'');
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.style.height=H+'px';svg.innerHTML=g;
}
