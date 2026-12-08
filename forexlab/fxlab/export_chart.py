"""Self-contained HTML trade-map charts.

One file per symbol/timeframe. No network, no CDN, no build step: open it
in a browser and every backtested trade is drawn the way the long/short
position tool draws it - a green reward box from entry to target, a red
risk box from entry to stop, spanning the bars the trade was open, with
the realised path line from entry fill to exit fill.
"""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np
import pandas as pd

MAX_BARS = 60_000


def _decimate(bars: pd.DataFrame, limit: int = MAX_BARS) -> tuple[pd.DataFrame, int]:
    if len(bars) <= limit:
        return bars, 1
    step = int(np.ceil(len(bars) / limit))
    g = np.arange(len(bars)) // step
    out = bars.groupby(g).agg({"open": "first", "high": "max", "low": "min",
                               "close": "last"})
    out.index = bars.index[::step][:len(out)]
    return out, step


def write(path: str | Path, symbol: str, tf: str, bars: pd.DataFrame,
          led: pd.DataFrame, stats: dict, note: str = "") -> Path:
    bars2, step = _decimate(bars)
    # pandas 3 indexes can carry microsecond resolution, so astype("int64")
    # is NOT always nanoseconds. Convert through an explicit second-
    # resolution dtype instead of dividing by a guessed factor.
    t = (bars2.index.tz_convert("UTC").tz_localize(None)
         .to_numpy(dtype="datetime64[s]").astype("int64"))
    arr = np.column_stack([t, bars2.open, bars2.high, bars2.low, bars2.close])
    bar_js = json.dumps([[int(r[0])] + [round(float(x), 6) for x in r[1:]]
                         for r in arr])

    tr = []
    if led is not None and not led.empty:
        for _, x in led.iterrows():
            tp = x.tp2 if pd.notna(x.tp2) else x.tp1
            tr.append({
                "ti": int(x.ts_in.timestamp()), "to": int(x.ts_out.timestamp()),
                "pi": round(float(x.price_in), 6), "po": round(float(x.price_out), 6),
                "sl": round(float(x.sl), 6), "tp": round(float(tp), 6),
                "sd": int(x.side), "r": round(float(x.r_multiple), 3),
                "pp": round(float(x.pips), 1), "st": str(x.setup),
                "ex": str(x.exit_reason), "ss": str(x.session),
                "sc": round(float(x.score), 1), "bh": int(x.bars_held),
                "mae": round(float(x.mae_pips), 1), "mfe": round(float(x.mfe_pips), 1),
            })
    tr_js = json.dumps(tr)
    stat_js = json.dumps(stats)
    dec = (f"Bars aggregated {step}:1 for rendering ({len(bars):,} source bars). "
           "Trade boxes are drawn from exact timestamps and are unaffected."
           if step > 1 else "")

    html = _TEMPLATE.replace("__SYMBOL__", symbol).replace("__TF__", tf) \
        .replace("__BARS__", bar_js).replace("__TRADES__", tr_js) \
        .replace("__STATS__", stat_js).replace("__NOTE__", note + " " + dec)
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(html, encoding="utf-8")
    return p


def write_index(path: str | Path, rows: list[dict], note: str = "") -> Path:
    """League table. Accepts either `tf` or `timeframe` as the key, so rows
    read back from cached per-cell results work as well as freshly built
    ones."""
    rows = [{**r, "tf": r.get("tf", r.get("timeframe")),
             "file": r.get("file", f"{r['symbol']}_"
                                   f"{r.get('tf', r.get('timeframe'))}.html")}
            for r in rows]
    body = "\n".join(
        f"<tr><td><a href='{r['file']}'>{r['symbol']}</a></td><td>{r['tf']}</td>"
        f"<td class=n>{r['trades']}</td><td class=n>{r['win_rate_pct']}</td>"
        f"<td class='n {'g' if r['expectancy_R']>0 else 'r'}'>{r['expectancy_R']:+.3f}</td>"
        f"<td class='n {'g' if r['total_R']>0 else 'r'}'>{r['total_R']:+.1f}</td>"
        f"<td class=n>{r['profit_factor']}</td><td class=n>{r['max_dd_R']}</td>"
        f"<td class=n>{r['sqn']}</td><td class=n>{r['years']}</td></tr>"
        for r in rows)
    p = Path(path)
    p.write_text(_INDEX.replace("__ROWS__", body).replace("__NOTE__", note),
                 encoding="utf-8")
    return p


_INDEX = """<!doctype html><html><head><meta charset=utf-8>
<title>fxlab - trade maps</title><style>
*{box-sizing:border-box}body{margin:0;background:#0d1117;color:#c9d1d9;
font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;padding:28px}
h1{font-size:19px;margin:0 0 4px;color:#e6edf3}
.note{background:#1c2128;border-left:3px solid #d29922;padding:12px 14px;
margin:16px 0 22px;color:#9aa5b1;font-size:12.5px;max-width:980px;white-space:pre-wrap}
table{border-collapse:collapse;font-size:13px}
th,td{padding:7px 13px;border-bottom:1px solid #21262d;text-align:left}
th{color:#7d8590;font-weight:600;text-transform:uppercase;font-size:10.5px;letter-spacing:.06em}
td.n{text-align:right;font-variant-numeric:tabular-nums}
a{color:#58a6ff;text-decoration:none}a:hover{text-decoration:underline}
.g{color:#3fb950}.r{color:#f85149}tr:hover td{background:#161b22}
</style></head><body>
<h1>fxlab &mdash; backtested trade maps</h1>
<div class=note>__NOTE__</div>
<table><thead><tr><th>Symbol</th><th>TF</th><th>Trades</th><th>Win %</th>
<th>Exp R</th><th>Total R</th><th>PF</th><th>MaxDD R</th><th>SQN</th><th>Years</th>
</tr></thead><tbody>__ROWS__</tbody></table></body></html>"""


_TEMPLATE = r"""<!doctype html><html><head><meta charset=utf-8>
<title>__SYMBOL__ __TF__ - fxlab trade map</title><style>
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#0d1117;color:#c9d1d9;
font:13px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;overflow:hidden}
#wrap{display:flex;height:100%}
#main{flex:1;display:flex;flex-direction:column;min-width:0}
#top{padding:8px 12px;border-bottom:1px solid #21262d;display:flex;
gap:16px;align-items:center;flex-wrap:wrap;background:#010409}
#top h1{font-size:14px;margin:0;color:#e6edf3;font-weight:600}
.kv{color:#7d8590;font-size:11.5px}.kv b{color:#e6edf3;font-weight:600}
.g{color:#3fb950}.r{color:#f85149}
#cvwrap{flex:1;position:relative;min-height:0}
canvas{display:block;position:absolute;inset:0;cursor:crosshair}
#side{width:300px;border-left:1px solid #21262d;display:flex;
flex-direction:column;background:#010409}
#ctl{padding:8px 10px;border-bottom:1px solid #21262d;display:flex;
flex-wrap:wrap;gap:5px}
button{background:#21262d;color:#c9d1d9;border:1px solid #30363d;border-radius:5px;
padding:3px 8px;font:inherit;font-size:11px;cursor:pointer}
button:hover{background:#30363d}button.on{background:#1f6feb;border-color:#1f6feb;color:#fff}
#list{flex:1;overflow-y:auto}
.t{padding:5px 10px;border-bottom:1px solid #161b22;cursor:pointer;font-size:11.5px;
display:flex;justify-content:space-between;gap:8px}
.t:hover{background:#161b22}.t.sel{background:#1f6feb22;border-left:2px solid #1f6feb}
.t .m{color:#7d8590;font-size:10.5px}
#hint{padding:6px 10px;border-top:1px solid #21262d;color:#6e7681;font-size:10.5px}
#tip{position:absolute;pointer-events:none;background:#161b22ee;border:1px solid #30363d;
border-radius:6px;padding:7px 9px;font-size:11px;display:none;z-index:9;white-space:pre;
box-shadow:0 4px 14px #0008}
#note{padding:6px 12px;background:#1c2128;color:#9aa5b1;font-size:11px;
border-bottom:1px solid #21262d}
</style></head><body>
<div id=wrap><div id=main>
<div id=top><h1>__SYMBOL__ &middot; __TF__</h1><div id=stats></div></div>
<div id=note>__NOTE__</div>
<div id=cvwrap><canvas id=cv></canvas><div id=tip></div></div>
</div><div id=side>
<div id=ctl>
<button id=bAll class=on>all</button><button id=bWin>wins</button>
<button id=bLoss>losses</button><button id=bLong>long</button>
<button id=bShort>short</button><button id=bFit>fit all</button>
<button id=bView>signal view</button>
</div>
<div id=list></div>
<div id=hint>wheel = zoom &middot; drag = pan &middot; click a trade to centre
&middot; &larr;/&rarr; step trades &middot; f = fit</div>
</div></div>
<script>
const BARS=__BARS__, TRADES=__TRADES__, STATS=__STATS__;
const cv=document.getElementById('cv'), ctx=cv.getContext('2d');
const tip=document.getElementById('tip');
let i0=0,i1=BARS.length,sel=-1,filter='all',dpr=1;
// 'outcome' spans entry to exit, which is hindsight. 'signal' projects a
// fixed horizon forward from the bar the setup fired and hides the
// result: what you could actually see at the time. HORIZON matches the
// Pine script's projBars default.
let view='outcome'; const HORIZON=40;

// timestamp -> nearest bar index (bars are sorted)
function tToI(t){let lo=0,hi=BARS.length-1;while(lo<hi){const m=(lo+hi)>>1;
 if(BARS[m][0]<t)lo=m+1;else hi=m;}return lo;}

function visible(){return TRADES.filter(t=>{
 if(filter==='win')return t.r>0; if(filter==='loss')return t.r<=0;
 if(filter==='long')return t.sd>0; if(filter==='short')return t.sd<0; return true;});}

function resize(){dpr=window.devicePixelRatio||1;const r=cv.parentElement.getBoundingClientRect();
 cv.width=r.width*dpr;cv.height=r.height*dpr;cv.style.width=r.width+'px';
 cv.style.height=r.height+'px';draw();}

const PADR=66,PADB=22,PADT=8;
function geom(){const W=cv.width/dpr,H=cv.height/dpr;
 const n=Math.max(1,i1-i0),cw=(W-PADR)/n;
 let lo=Infinity,hi=-Infinity;
 for(let i=Math.max(0,i0);i<Math.min(BARS.length,i1);i++){
   if(BARS[i][3]<lo)lo=BARS[i][3]; if(BARS[i][2]>hi)hi=BARS[i][2];}
 const t0=BARS[Math.max(0,Math.min(BARS.length-1,i0))][0],
       t1=BARS[Math.max(0,Math.min(BARS.length-1,i1-1))][0];
 for(const t of visible()){ if(t.to<t0||t.ti>t1)continue;
   lo=Math.min(lo,t.sl,t.tp,t.pi); hi=Math.max(hi,t.sl,t.tp,t.pi);
   if(view!=='signal'){lo=Math.min(lo,t.po); hi=Math.max(hi,t.po);}}
 if(!isFinite(lo)){lo=0;hi=1;}
 const pad=(hi-lo)*0.06||1e-6; lo-=pad;hi+=pad;
 return {W,H,cw,lo,hi,
  x:i=>(i-i0)*cw, y:p=>PADT+(hi-p)/(hi-lo)*(H-PADB-PADT),
  px:x=>i0+x/cw, py:y=>hi-(y-PADT)/(H-PADB-PADT)*(hi-lo)};}

function fmt(p){return p.toFixed(BARS[0][4]>20?3:5);}
function dstr(ts){return new Date(ts*1000).toISOString().slice(0,16).replace('T',' ');}
function axstr(ts,span){const s=new Date(ts*1000).toISOString();
 return span>86400*30?s.slice(0,10):span>86400*2?s.slice(5,10):s.slice(5,16).replace('T',' ');}

function draw(){const g=geom();ctx.setTransform(dpr,0,0,dpr,0,0);
 ctx.clearRect(0,0,g.W,g.H);ctx.fillStyle='#0d1117';ctx.fillRect(0,0,g.W,g.H);
 // price grid
 ctx.font='10px ui-monospace';ctx.textBaseline='middle';
 const ticks=6;
 for(let k=0;k<=ticks;k++){const p=g.lo+(g.hi-g.lo)*k/ticks,y=g.y(p);
  ctx.strokeStyle='#161b22';ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(g.W-PADR,y);ctx.stroke();
  ctx.fillStyle='#6e7681';ctx.fillText(fmt(p),g.W-PADR+5,y);}
 // time grid
 const n=i1-i0,stepT=Math.max(1,Math.ceil(n/8));
 ctx.textBaseline='top';
 for(let i=Math.max(0,i0);i<Math.min(BARS.length,i1);i+=stepT){const x=g.x(i);
  ctx.strokeStyle='#161b22';ctx.beginPath();ctx.moveTo(x,PADT);ctx.lineTo(x,g.H-PADB);ctx.stroke();
  ctx.fillStyle='#6e7681';
  ctx.fillText(axstr(BARS[i][0],BARS[Math.min(BARS.length-1,i1-1)][0]-BARS[Math.max(0,i0)][0]),
               x+3,g.H-PADB+4);}
 // candles (switch to a line when bars are sub-pixel)
 const a=Math.max(0,i0),b=Math.min(BARS.length,i1);
 if(g.cw<1.3){ctx.strokeStyle='#8b949e';ctx.lineWidth=1;ctx.beginPath();
  for(let i=a;i<b;i++){const x=g.x(i),y=g.y(BARS[i][4]);i===a?ctx.moveTo(x,y):ctx.lineTo(x,y);}
  ctx.stroke();}
 else{const bw=Math.max(1,g.cw*0.68);
  for(let i=a;i<b;i++){const [t,o,h,l,c]=BARS[i],x=g.x(i)+g.cw/2,up=c>=o;
   ctx.strokeStyle=up?'#3fb950':'#f85149';ctx.fillStyle=up?'#3fb95055':'#f8514955';
   ctx.beginPath();ctx.moveTo(x,g.y(h));ctx.lineTo(x,g.y(l));ctx.stroke();
   const y1=g.y(Math.max(o,c)),y2=g.y(Math.min(o,c));
   ctx.fillRect(x-bw/2,y1,bw,Math.max(1,y2-y1));
   ctx.strokeRect(x-bw/2,y1,bw,Math.max(1,y2-y1));}}
 // trades
 const vis=visible();
 for(let k=0;k<vis.length;k++){const t=vis[k];
  const ia=tToI(t.ti);
  const xa=g.x(ia),xb=g.x(view==='signal'?ia+HORIZON:tToI(t.to));
  if(xb<-40||xa>g.W-PADR+40)continue;
  const w=Math.max(2,xb-xa),isSel=(sel>=0&&vis[sel]===t);
  const yE=g.y(t.pi),yS=g.y(t.sl),yT=g.y(t.tp);
  ctx.fillStyle=isSel?'#3fb95055':'#3fb95026';
  ctx.fillRect(xa,Math.min(yE,yT),w,Math.abs(yT-yE));
  ctx.fillStyle=isSel?'#f8514955':'#f8514926';
  ctx.fillRect(xa,Math.min(yE,yS),w,Math.abs(yS-yE));
  ctx.strokeStyle=isSel?'#e6edf3':'#3fb95070';ctx.lineWidth=isSel?1.5:1;
  ctx.strokeRect(xa,Math.min(yE,yT),w,Math.abs(yT-yE));
  ctx.strokeStyle=isSel?'#e6edf3':'#f8514970';
  ctx.strokeRect(xa,Math.min(yE,yS),w,Math.abs(yS-yE));
  // realised path: hindsight, so signal view leaves it out
  if(view!=='signal'){
   ctx.strokeStyle=t.r>0?'#56d364':'#ff7b72';ctx.lineWidth=isSel?2.5:1.6;
   ctx.beginPath();ctx.moveTo(xa,yE);ctx.lineTo(xb,g.y(t.po));ctx.stroke();}
  // direction marker
  ctx.fillStyle=t.sd>0?'#3fb950':'#f85149';ctx.beginPath();
  const yy=yE,s=4;
  if(t.sd>0){ctx.moveTo(xa,yy+s*1.6);ctx.lineTo(xa-s,yy+s*3);ctx.lineTo(xa+s,yy+s*3);}
  else{ctx.moveTo(xa,yy-s*1.6);ctx.lineTo(xa-s,yy-s*3);ctx.lineTo(xa+s,yy-s*3);}
  ctx.closePath();ctx.fill();}
 ctx.lineWidth=1;}

function stats(){const v=visible();const n=v.length;
 const wr=n?100*v.filter(t=>t.r>0).length/n:0;
 const er=n?v.reduce((s,t)=>s+t.r,0)/n:0, tr=v.reduce((s,t)=>s+t.r,0);
 document.getElementById('stats').innerHTML=
  `<span class=kv>shown <b>${n}</b></span> <span class=kv>win <b>${wr.toFixed(1)}%</b></span>`+
  ` <span class=kv>exp <b class=${er>0?'g':'r'}>${er>=0?'+':''}${er.toFixed(3)}R</b></span>`+
  ` <span class=kv>total <b class=${tr>0?'g':'r'}>${tr>=0?'+':''}${tr.toFixed(1)}R</b></span>`+
  ` <span class=kv>PF <b>${STATS.profit_factor}</b></span>`+
  ` <span class=kv>maxDD <b>${STATS.max_dd_R}R</b></span>`+
  ` <span class=kv>SQN <b>${STATS.sqn}</b></span>`;}

function list(){const v=visible();
 document.getElementById('list').innerHTML=v.map((t,k)=>
  `<div class="t${k===sel?' sel':''}" data-k=${k}><span>`+
  `<b style="color:${t.sd>0?'#3fb950':'#f85149'}">${t.sd>0?'L':'S'}</b> ${t.st}`+
  `<div class=m>${dstr(t.ti)} &rarr; ${t.ex}</div></span>`+
  `<span style="text-align:right"><b class=${t.r>0?'g':'r'}>${t.r>=0?'+':''}${t.r.toFixed(2)}R</b>`+
  `<div class=m>${t.pp>=0?'+':''}${t.pp}p</div></span></div>`).join('');
 [...document.querySelectorAll('.t')].forEach(e=>e.onclick=()=>centre(+e.dataset.k));}

function centre(k){const v=visible();if(!v[k])return;sel=k;const t=v[k];
 const a=tToI(t.ti),b=tToI(t.to),span=Math.max(40,(b-a)*5);
 i0=Math.max(0,Math.round((a+b)/2-span/2));i1=Math.min(BARS.length,i0+span);
 list();draw();document.querySelector('.t.sel')?.scrollIntoView({block:'nearest'});}

function fit(){const v=visible();if(!v.length){i0=0;i1=BARS.length;}
 else{i0=Math.max(0,tToI(v[0].ti)-20);i1=Math.min(BARS.length,tToI(v[v.length-1].to)+20);}
 draw();}

cv.addEventListener('wheel',e=>{e.preventDefault();const g=geom();
 const at=g.px(e.offsetX),f=e.deltaY>0?1.16:1/1.16;
 let n=Math.round((i1-i0)*f);n=Math.max(25,Math.min(BARS.length,n));
 const frac=(at-i0)/Math.max(1,i1-i0);
 i0=Math.round(at-frac*n);i1=i0+n;
 if(i0<0){i0=0;i1=n;} if(i1>BARS.length){i1=BARS.length;i0=Math.max(0,i1-n);}
 draw();},{passive:false});

let drag=null;
cv.addEventListener('mousedown',e=>drag={x:e.offsetX,i0,i1});
window.addEventListener('mouseup',()=>drag=null);
cv.addEventListener('mousemove',e=>{
 if(drag){const g=geom(),d=Math.round((drag.x-e.offsetX)/g.cw),n=drag.i1-drag.i0;
  i0=drag.i0+d;i1=drag.i1+d;
  if(i0<0){i0=0;i1=n;} if(i1>BARS.length){i1=BARS.length;i0=i1-n;} draw();return;}
 const g=geom();let best=null,bd=1e9;
 for(const t of visible()){const xa=g.x(tToI(t.ti)),xb=g.x(tToI(t.to));
  if(e.offsetX>=xa-3&&e.offsetX<=xb+3){const d=Math.abs(e.offsetY-g.y(t.pi));
   if(d<bd){bd=d;best=t;}}}
 if(best&&bd<260){tip.style.display='block';
  tip.style.left=Math.min(e.offsetX+14,g.W-250)+'px';
  tip.style.top=Math.min(e.offsetY+14,g.H-170)+'px';
  tip.textContent=
   `${best.sd>0?'LONG':'SHORT'}  ${best.st}\nscore   ${best.sc}\n`+
   `in      ${dstr(best.ti)}  @ ${fmt(best.pi)}\n`+
   `out     ${dstr(best.to)}  @ ${fmt(best.po)}\n`+
   `stop    ${fmt(best.sl)}\ntarget  ${fmt(best.tp)}\n`+
   `result  ${best.r>=0?'+':''}${best.r}R  (${best.pp>=0?'+':''}${best.pp} pips)\n`+
   `exit    ${best.ex}   bars ${best.bh}\nsession ${best.ss}\n`+
   `MAE ${best.mae}p   MFE ${best.mfe}p`;}
 else tip.style.display='none';});
cv.addEventListener('mouseleave',()=>tip.style.display='none');

window.addEventListener('keydown',e=>{
 if(e.key==='ArrowRight')centre(Math.min(visible().length-1,sel+1));
 else if(e.key==='ArrowLeft')centre(Math.max(0,sel-1));
 else if(e.key==='f'){fit();}});

const btns={bAll:'all',bWin:'win',bLoss:'loss',bLong:'long',bShort:'short'};
for(const [id,v] of Object.entries(btns))document.getElementById(id).onclick=()=>{
 filter=v;sel=-1;Object.keys(btns).forEach(k=>
  document.getElementById(k).classList.toggle('on',k===id));
 stats();list();fit();};
document.getElementById('bFit').onclick=fit;
document.getElementById('bView').onclick=function(){
 view = view==='outcome' ? 'signal' : 'outcome';
 this.classList.toggle('on', view==='signal');
 this.textContent = view==='signal' ? 'signal view' : 'outcome view';
 draw();};
window.addEventListener('resize',resize);
stats();list();resize();fit();
</script></body></html>"""
