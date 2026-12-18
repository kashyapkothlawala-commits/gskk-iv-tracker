// Shared helpers for all pages
const $=id=>document.getElementById(id);
const f=v=>v==null||v===''?'':(+v).toFixed(2).replace(/\.?0+$/,'');
const dmy=d=>d?d.slice(0,10).split('-').reverse().join('-'):'';
const sgn=v=>v==null?'':`<span class="${v>0?'up':v<0?'down':'mute'}">${v>0?'+':''}${f(v)}</span>`;
const safe=s=>s.replace(/[^A-Z0-9_-]/g,'_');
const getJSON=u=>fetch(u+(u.includes('?')?'&':'?')+'v='+Date.now()).then(r=>{if(!r.ok)throw new Error(u);return r.json()});
function saveCSV(name,rows){const t=rows.map(r=>r.map(v=>v==null?'':(''+v).includes(',')?`"${v}"`:v).join(',')).join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t],{type:'text/csv'}));a.download=name;a.click()}
// sortable table: cols=[[key,label,renderFn?,cls?]], rows=array of objects
function table(el,cols,rows,opts={}){
  let key=opts.sort||cols[0][0],dir=opts.dir||1;
  const draw=()=>{
    const list=[...rows].sort((a,b)=>{const x=a[key],y=b[key];
      if(x==null||x==='')return 1;if(y==null||y==='')return -1;return (x>y?1:x<y?-1:0)*dir});
    el.innerHTML='<thead><tr>'+cols.map(([k,l,,c])=>`<th data-k="${k}" class="${c||''}">${l}</th>`).join('')+'</tr></thead><tbody>'+
      list.map(r=>`<tr data-s="${r.s||''}">`+cols.map(([k,,fn,c])=>`<td class="${c||''}">${fn?fn(r[k],r):r[k]??''}</td>`).join('')+'</tr>').join('')+'</tbody>';
  };
  el.onclick=e=>{const th=e.target.closest('th');if(th){const k=th.dataset.k;dir=key===k?-dir:-1;key=k;draw();return}
    const tr=e.target.closest('tbody tr');if(tr&&opts.click)opts.click(tr.dataset.s)};
  draw();return {set(r){rows=r;draw()}};
}
// tiny bar chart (SVG) for {label:value}
function bars(svg,obj,opts={}){
  const ks=Object.keys(obj);if(!ks.length){svg.style.height='30px';svg.innerHTML='<text x="10" y="20" font-size="12" fill="gray">Haju data ochho chhe</text>';return}
  const W=svg.clientWidth||400,H=opts.h||160,L=30,B=18,T=8,vals=ks.map(k=>obj[k]);
  const mx=Math.max(...vals.map(Math.abs),0.01),bw=(W-L-4)/ks.length,y0=T+(H-T-B)/2;
  let g=`<line x1="${L}" x2="${W}" y1="${y0}" y2="${y0}" stroke="gray" stroke-width=".5"/>`;
  ks.forEach((k,i)=>{const v=obj[k],h=Math.abs(v)/mx*(H-T-B)/2,x=L+i*bw+1;
    g+=`<rect x="${x}" y="${v>=0?y0-h:y0}" width="${Math.max(1,bw-2)}" height="${h}" fill="${v>=0?'var(--down)':'var(--up)'}"><title>${k}: ${f(v)}</title></rect>`;
    const step=Math.ceil(ks.length/16);if(i%step==0)g+=`<text x="${x+bw/2}" y="${H-4}" font-size="10" text-anchor="middle" fill="gray">${opts.lab?opts.lab(k):k}</text>`});
  g+=`<text x="${L-4}" y="${T+8}" font-size="10" text-anchor="end" fill="gray">+${f(mx)}</text><text x="${L-4}" y="${H-B}" font-size="10" text-anchor="end" fill="gray">-${f(mx)}</text>`;
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.style.height=H+'px';svg.innerHTML=g;
}
