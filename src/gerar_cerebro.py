#!/usr/bin/env python3
"""Gera cerebro.html: visualização interativa da Memória Neural real.
Clique num neurônio e a ativação se espalha pelas sinapses com peso,
mostrando o que a memória lembra por associação, com confiança e procedência."""
import json
import sqlite3
from pathlib import Path

LAB = Path(__file__).parent
con = sqlite3.connect(LAB / "memoria_derivada.db")
con.row_factory = sqlite3.Row
nodes = [dict(r) for r in con.execute("SELECT * FROM nodes")]
edges = [dict(r) for r in con.execute(
    "SELECT e.*, COALESCE(l.effective_weight, e.weight) AS weight, "
    "COALESCE(l.uses, 0) AS uses, l.last_used AS last_used FROM edges e "
    "LEFT JOIN learning_state l ON l.src=e.src AND l.rel=e.rel AND l.dst=e.dst")]
# Decaimento real na leitura: peso efetivo cai com dias sem uso, com piso;
# identidade decai 10x mais devagar. Determinístico a partir de last_used.
import math
from datetime import date
PROTECTED = {"founded", "partnerOf", "characterOf", "assistantOf"}
for e in edges:
    last = e.get("last_used") or "2026-12-30"
    days = max(0, (date.today() - date.fromisoformat(last)).days)
    lam = 0.001 if e["rel"] in PROTECTED else 0.01
    e["weight"] = max(e["weight"] * 0.25, e["weight"] * math.exp(-lam * days))
data = json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False).replace("</", "<\\/")

html = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Memória Neural — Cérebro da ThePrompt</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#050b1d;color:#e8f4ff}
header{padding:14px 16px 8px}h1{margin:0;font-size:20px;letter-spacing:.02em}
h1 span{color:#22d3ee}.sub{color:#93a7c9;font-size:13px;margin-top:4px}
.bar{display:flex;gap:8px;padding:8px 16px;flex-wrap:wrap}
input{flex:1;min-width:180px;background:#0a1633;border:1px solid #1e3a6e;color:#e8f4ff;
border-radius:10px;padding:10px 12px;font-size:15px}
button{background:#0a1633;border:1px solid #1e3a6e;color:#a5f3fc;border-radius:10px;
padding:10px 14px;font-size:14px;cursor:pointer}
#wrap{display:flex;flex-direction:column}
canvas{width:100%;height:52vh;display:block;touch-action:none}
#panel{padding:12px 16px 20px;border-top:1px solid #14295a;background:#07122b;min-height:180px}
#panel h2{margin:0 0 4px;font-size:17px;color:#a5f3fc}
.note{color:#b9cbe8;font-size:14px;line-height:1.45}
.fact{margin-top:10px;padding:10px 12px;background:#0a1a3d;border:1px solid #1e3a6e;border-radius:10px}
.fact b{color:#fff}.rel{color:#22d3ee;font-size:13px}
.meta{color:#7d93bd;font-size:12px;margin-top:3px}
.meter{height:6px;background:#12275c;border-radius:3px;margin-top:6px}
.meter i{display:block;height:100%;background:linear-gradient(90deg,#0ea5e9,#22d3ee);border-radius:3px}
.legend{display:flex;gap:12px;flex-wrap:wrap;padding:0 16px 6px;font-size:12px;color:#93a7c9}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
</style></head><body>
<header><h1>Memória <span>Neural</span></h1>
<div class="sub" id="stats"></div></header>
<div class="bar"><input id="q" placeholder="Buscar um neurônio… ex.: projeto, regra, meta">
<button id="reset">Resetar ativação</button></div>
<div class="legend" id="legend"></div>
<div id="wrap"><canvas id="c"></canvas><div id="panel">
<h2>Toque num neurônio</h2><div class="note">A ativação se espalha pelas sinapses mais fortes,
como lembrar por associação. Cada fato mostra peso, confiança e de onde veio.
Fato com confiança abaixo de 0,8 não é afirmado — fica na fila de revisão.</div>
</div></div>
<script>
const DATA=__DATA__;
const COLORS={Person:'#f472b6',Organization:'#22d3ee',Project:'#818cf8',Goal:'#facc15',
Offer:'#34d399',Rule:'#fb923c',Failure:'#f87171',Character:'#e879f9',Program:'#38bdf8',
Milestone:'#a3e635',Requirement:'#fbbf24',Niche:'#2dd4bf',Process:'#c084fc',State:'#94a3b8'};
const byId={};DATA.nodes.forEach(n=>byId[n.id]=n);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
document.getElementById('stats').textContent=
 DATA.nodes.length+' neurônios · '+DATA.edges.length+' sinapses · camada derivada da memória real, somente leitura';
const classes=[...new Set(DATA.nodes.map(n=>n.class))];
document.getElementById('legend').innerHTML=classes.map(k=>
 '<span><span class="dot" style="background:'+(COLORS[k]||'#94a3b8')+'"></span>'+k+'</span>').join('');
const cv=document.getElementById('c'),ctx=cv.getContext('2d');
let W,H,nodes=DATA.nodes.map((n,i)=>({...n,x:0,y:0,vx:0,vy:0,
 r:7+Math.min(10,DATA.edges.filter(e=>e.src===n.id||e.dst===n.id).length*1.6)}));
const pos={};nodes.forEach(n=>pos[n.id]=n);
let activation={},selected=null,pulse=0;
function resize(){const r=cv.getBoundingClientRect();W=cv.width=r.width*devicePixelRatio;
 H=cv.height=r.height*devicePixelRatio;
 nodes.forEach((n,i)=>{if(!n.x){const a=i/nodes.length*Math.PI*2;
  n.x=W/2+Math.cos(a)*W*0.36;n.y=H/2+Math.sin(a)*H*0.36;}});}
addEventListener('resize',resize);resize();
function step(){
 for(const a of nodes){a.vx*=0.86;a.vy*=0.86;
  for(const b of nodes){if(a===b)continue;let dx=a.x-b.x,dy=a.y-b.y,d2=dx*dx+dy*dy+40;
   let f=9000*devicePixelRatio/d2;a.vx+=dx/Math.sqrt(d2)*f;a.vy+=dy/Math.sqrt(d2)*f;}
  a.vx+=(W/2-a.x)*0.0016;a.vy+=(H/2-a.y)*0.0016;}
 for(const e of DATA.edges){const a=pos[e.src],b=pos[e.dst];if(!a||!b)continue;
  let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1,f=(d-130*devicePixelRatio)*0.004*(0.4+e.weight);
  a.vx+=dx/d*f;a.vy+=dy/d*f;b.vx-=dx/d*f;b.vy-=dy/d*f;}
 for(const n of nodes){n.x+=n.vx;n.y+=n.vy;
  n.x=Math.max(24*devicePixelRatio,Math.min(W-24*devicePixelRatio,n.x));
  n.y=Math.max(24*devicePixelRatio,Math.min(H-24*devicePixelRatio,n.y));}
}
function draw(){step();pulse+=0.05;ctx.clearRect(0,0,W,H);
 for(const e of DATA.edges){const a=pos[e.src],b=pos[e.dst];if(!a||!b)continue;
  const act=Math.min(activation[e.src]||0,activation[e.dst]||0);
  ctx.strokeStyle=act>0.05?'rgba(34,211,238,'+(0.25+act*0.75)+')':'rgba(56,90,160,0.35)';
  ctx.lineWidth=(0.6+e.weight*2.2+act*2.5)*devicePixelRatio;
  ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}
 for(const n of nodes){const act=activation[n.id]||0;
  const r=(n.r+act*7+Math.sin(pulse+n.x)*act*1.5)*devicePixelRatio;
  ctx.beginPath();ctx.arc(n.x,n.y,r,0,7);
  ctx.fillStyle=COLORS[n.class]||'#94a3b8';ctx.globalAlpha=selected&&act<0.03?0.35:1;ctx.fill();
  ctx.globalAlpha=1;
  if(act>0.25||n===selected){ctx.strokeStyle='#a5f3fc';ctx.lineWidth=2*devicePixelRatio;ctx.stroke();}
  ctx.fillStyle='#dbeafe';ctx.font=(11*devicePixelRatio)+'px system-ui';ctx.textAlign='center';
  const label=n.label.length>26?n.label.slice(0,25)+'…':n.label;
  ctx.fillText(label,n.x,n.y+r+13*devicePixelRatio);}
 requestAnimationFrame(draw);}
draw();
function activate(seed){
 activation={[seed.id]:1};selected=seed;
 let frontier=[[seed.id,1]];
 for(let hop=0;hop<3;hop++){const next=[];
  for(const [id,val] of frontier)for(const e of DATA.edges){
   if(e.confidence<0.8)continue;
   let other=null;if(e.src===id)other=e.dst;else if(e.dst===id)other=e.src;
   if(!other)continue;const nv=val*e.weight*0.82;
   if(nv>(activation[other]||0)){activation[other]=nv;next.push([other,nv]);}}
  frontier=next;}
 const facts=DATA.edges.filter(e=>e.src===seed.id||e.dst===seed.id)
  .sort((a,b)=>b.weight*b.confidence-a.weight*a.confidence);
 const top=Object.entries(activation).filter(([id])=>id!==seed.id)
  .sort((a,b)=>b[1]-a[1]).slice(0,5);
 document.getElementById('panel').innerHTML='<h2>'+esc(seed.label)+'</h2>'+
  '<div class="note">'+esc(seed.note||'')+'</div>'+
  (top.length?'<div class="note" style="margin-top:8px">Lembrou por associação: <b>'+
   top.map(([id,v])=>esc(byId[id].label)+' ('+v.toFixed(2)+')').join(' · ')+'</b></div>':'')+
  facts.map(e=>{const other=e.src===seed.id?byId[e.dst]:byId[e.src];
   const dir=e.src===seed.id?'→':'←';
   const review=e.confidence<0.8?' · NA FILA DE REVISÃO, não afirmado':'';
   return '<div class="fact"><span class="rel">'+esc(e.rel)+' '+dir+'</span> <b>'+esc(other.label)+'</b>'+
   '<div class="meter"><i style="width:'+Math.round(e.weight*100)+'%"></i></div>'+
   '<div class="meta">peso '+e.weight.toFixed(2)+' · confiança '+e.confidence.toFixed(2)+
   (e.valid_from?' · desde '+e.valid_from:'')+(e.valid_to?' · até '+e.valid_to:'')+
   review+'<br>fonte: '+e.provenance+'</div></div>';}).join('');
}
cv.addEventListener('pointerdown',ev=>{const r=cv.getBoundingClientRect();
 const x=(ev.clientX-r.left)*devicePixelRatio,y=(ev.clientY-r.top)*devicePixelRatio;
 let best=null,bd=1e18;for(const n of nodes){const d=Math.hypot(n.x-x,n.y-y);
  if(d<bd){bd=d;best=n;}}
 if(best&&bd<44*devicePixelRatio)activate(best);});
document.getElementById('reset').onclick=()=>{activation={};selected=null;};
document.getElementById('q').addEventListener('input',ev=>{
 const q=ev.target.value.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
 if(q.length<3)return;
 const hit=nodes.find(n=>(n.label+' '+(n.aliases||'')).toLowerCase()
  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').includes(q));
 if(hit)activate(hit);});
</script></body></html>"""

out = LAB / "cerebro.html"
out.write_text(html.replace("__DATA__", data), encoding="utf-8")
print(f"{out} gerado: {len(nodes)} neurônios, {len(edges)} sinapses, {out.stat().st_size//1024} KB")
