"use client";
import {useEffect,useId,useMemo,useRef,useState} from "react";
import type {PointerEvent as ReactPointerEvent} from "react";
import type {IctWorkspace,TerminalSignal} from "@/lib/apiClient";
type Bar=IctWorkspace["bars"][number];
export type FormingBar=Bar&{provisional:true;samples:number;as_of:string};
type Point={date:string;price:number};
type Tool="cursor"|"level"|"trend"|"fib"|"ray"|"vertical"|"box"|"measure"|"position";
type Drawing={kind:Exclude<Tool,"cursor">;a:Point;b?:Point;c?:Point};
const tools: {id:Tool;icon:string;name:string}[]=[{id:"cursor",icon:"＋",name:"Crosshair / pan"},{id:"trend",icon:"↗",name:"Trend line"},{id:"level",icon:"—",name:"Horizontal line"},{id:"ray",icon:"⇢",name:"Horizontal ray"},{id:"vertical",icon:"│",name:"Vertical time marker"},{id:"fib",icon:"Fib",name:"Fibonacci retracement"},{id:"box",icon:"▭",name:"Rectangle / zone"},{id:"measure",icon:"↔",name:"Price and bar range"},{id:"position",icon:"R:R",name:"Position planner: entry, stop, target"}];
function validPoint(p:unknown):p is Point {if(!p||typeof p!=="object")return false;const x=p as Point;return typeof x.date==="string"&&Number.isFinite(Date.parse(x.date))&&typeof x.price==="number"&&Number.isFinite(x.price)&&x.price>0}
function readDrawings(key:string):Drawing[]{try{const a=JSON.parse(localStorage.getItem(key)??"[]");if(!Array.isArray(a))return [];return a.filter((d:Drawing)=>d&&tools.some(t=>t.id===d.kind&&t.id!=="cursor")&&validPoint(d.a)&&(["level","vertical","ray"].includes(d.kind)||validPoint(d.b))&&(d.kind!=="position"||validPoint(d.c))).slice(-50)}catch{return []}}
function bands(bars:Bar[]){return bars.map((_,i)=>{if(i<19)return null;const a=bars.slice(i-19,i+1).map(b=>b.close);const m=a.reduce((s,v)=>s+v,0)/20;const sd=Math.sqrt(a.reduce((s,v)=>s+(v-m)**2,0)/20);return {upper:m+2*sd,lower:m-2*sd}})}
function atr(bars:Bar[]){return bars.map((b,i)=>{if(i<14)return null;let total=0;for(let j=i-13;j<=i;j++){const x=bars[j],p=bars[j-1].close;total+=Math.max(x.high-x.low,Math.abs(x.high-p),Math.abs(x.low-p))}return total/14})}
function heikin(bars:Bar[]){let o=0,c=0;return bars.map((b,i)=>{const close=(b.open+b.high+b.low+b.close)/4;const open=i?(o+c)/2:(b.open+b.close)/2;o=open;c=close;return {...b,open,close,high:Math.max(b.high,open,close),low:Math.min(b.low,open,close)}})}
const W=1000,H=520,L=14,R=898,T=18,B=440;
const fmt=(n:number)=>n.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
function moving(bars:Bar[],n:number,ema:boolean){
 let value=0;
 return bars.map((b,i)=>{
   if(i===0)value=b.close;
   else value=ema?(2/(n+1))*b.close+(1-2/(n+1))*value:value;
   if(i<n-1)return null;
   if(!ema)return bars.slice(i-n+1,i+1).reduce((s,x)=>s+x.close,0)/n;
   return value;
 });
}
function rsi(bars:Bar[]){
 return bars.map((b,i)=>{if(i<14)return null;let up=0,down=0;
 for(let j=i-13;j<=i;j++){const d=bars[j].close-bars[j-1].close;up+=Math.max(d,0);down+=Math.max(-d,0)}
 return down===0?up===0?50:100:100-100/(1+up/down);
 });
}
type Props={data:Pick<IctWorkspace,"asset"|"bars"|"zones"|"targets"|"structure">;signal?:TerminalSignal|null;frame?:string;liveQuote?:number|null;forming?:FormingBar|null;mt5?:boolean;quoteLabel?:string};
export function PriceChart(props:Props){return <ChartWorkspace key={props.data.asset+"|"+(props.frame??"daily")} {...props}/>}
function ChartWorkspace({data,signal=null,frame="daily",liveQuote=null,forming=null,mt5=false,quoteLabel="LIVE BID"}:Props){
 const uid=useId().replace(/:/g,"");
 const partial=forming&&(!data.bars.length||Date.parse(forming.datetime)>Date.parse(data.bars[data.bars.length-1].datetime))&&[forming.open,forming.high,forming.low,forming.close].every(n=>Number.isFinite(n)&&n>0)&&forming.low<=Math.min(forming.open,forming.close)&&forming.high>=Math.max(forming.open,forming.close)?forming:null;
 const all=useMemo(()=>partial?[...data.bars,partial]:data.bars,[data.bars,partial]);
 const [count,setCount]=useState(90),[offset,setOffset]=useState(0),[kind,setKind]=useState<"candle"|"line"|"area"|"ohlc"|"heikin">("candle");
 const [showZones,setZones]=useState(true),[showTargets,setTargets]=useState(true),[showTrade,setTrade]=useState(true),[showStructure,setStructure]=useState(true);
 const [sma,setSma]=useState(false),[ema,setEma]=useState(false),[showRsi,setRsi]=useState(false),[log,setLog]=useState(false);
 const [tool,setTool]=useState<Tool>("cursor"),[drawings,setDrawings]=useState<Drawing[]>([]),[anchor,setAnchor]=useState<Point|null>(null),[second,setSecond]=useState<Point|null>(null);
 const [loaded,setLoaded]=useState(false),[snap,setSnap]=useState(false),[hideDrawings,setHideDrawings]=useState(false),[grid,setGrid]=useState(true),[band,setBand]=useState(false),[ema200,setEma200]=useState(false),[showAtr,setAtr]=useState(false),[priceScale,setPriceScale]=useState(1),[priceShift,setPriceShift]=useState(0),[showCrosshair,setCrosshair]=useState(true);
 const storageKey="macro-chart-drawings-v2:"+data.asset+":"+frame;
 useEffect(()=>{const timer=window.setTimeout(()=>{setDrawings(readDrawings(storageKey));setLoaded(true)},0);return()=>window.clearTimeout(timer)},[storageKey]);
 useEffect(()=>{if(loaded)try{localStorage.setItem(storageKey,JSON.stringify(drawings))}catch{/* local storage disabled */}},[drawings,loaded,storageKey]);
 const [hover,setHover]=useState<{index:number;price:number}|null>(null),[expanded,setExpanded]=useState(false);
 const svg=useRef<SVGSVGElement>(null);const drag=useRef<{x:number;offset:number}|null>(null);const axisDrag=useRef<{y:number;scale:number}|null>(null);
 useEffect(()=>{const el=svg.current;if(!el)return;const handler=(e:WheelEvent)=>{if(!e.ctrlKey&&!e.metaKey&&document.activeElement!==el)return;e.preventDefault();setCount(v=>Math.max(12,Math.min(Math.max(12,all.length),Math.round(v*(e.deltaY>0?1.15:.87)))))};el.addEventListener("wheel",handler,{passive:false});return()=>el.removeEventListener("wheel",handler)},[all.length]);
 const series=useMemo(()=>({sma:moving(all,20,false),ema:moving(all,50,true),ema200:moving(all,200,true),rsi:rsi(all),bands:bands(all),atr:atr(all),heikin:heikin(all)}),[all]);
 const end=Math.max(1,all.length-Math.min(offset,Math.max(0,all.length-12))),start=Math.max(0,end-count);
 const bars=all.slice(start,end);
 if(!bars.length)return <div className="rounded border border-dashed border-border py-16 text-center text-sm text-muted">No completed {frame} bars available. Collect or enable the corresponding data feed.</div>;
 const first=bars[0].datetime,last=bars[bars.length-1].datetime;
 const zones=data.zones.filter(z=>z.date<=last&&z.status!=="invalidated"&&z.status!=="filled").slice(-8);
 const targets=data.targets.slice(0,6);
 const lastClose=bars[bars.length-1].close;
 const displayBars=kind==="heikin"?series.heikin.slice(start,end):bars;
 const lows=displayBars.map(b=>b.low),highs=displayBars.map(b=>b.high);
 if(band)for(const b of series.bands.slice(start,end)){if(b){lows.push(b.lower);highs.push(b.upper)}}
 if(ema200)for(const v of series.ema200.slice(start,end)){if(v!=null){lows.push(v);highs.push(v)}}
 if(showZones){lows.push(...zones.map(z=>z.low));highs.push(...zones.map(z=>z.high))}
 if(showTargets){lows.push(...targets.map(z=>z.level));highs.push(...targets.map(z=>z.level))}
 if(showTrade&&signal){lows.push(signal.stop,signal.entry,signal.entry_limit,...signal.targets.map(t=>t.price));highs.push(signal.stop,signal.entry,signal.entry_limit,...signal.targets.map(t=>t.price))}
 const activeQuote=offset===0&&liveQuote!==null&&Number.isFinite(liveQuote)&&liveQuote>0?liveQuote:null;
 if(activeQuote!==null){lows.push(activeQuote);highs.push(activeQuote)}
 const transform=(v:number)=>log?Math.log(Math.max(v,.00001)):v;
 const inverse=(v:number)=>log?Math.exp(v):v;
 const min=transform(Math.min(...lows)),max=transform(Math.max(...highs)),span=Math.max(max-min,Math.abs(max)*.0001,.0001);
 const middle=(max+min)/2+span*priceShift,half=span*.56*priceScale;
 const top=middle+half,bot=middle-half,delta=top-bot;
 const y=(v:number)=>T+(top-transform(v))*(B-T)/delta;
 const plotWidth=(R-L)*(mt5 ? .90 : 1);
 const x=(i:number)=>L+(i+.5)*plotWidth/bars.length;
 const w=Math.max(1,Math.min(mt5?18:11,plotWidth/bars.length*.72));
 const indexFor=(date:string)=>{const target=Date.parse(date);const exact=all.findIndex(b=>Date.parse(b.datetime)===target);if(exact>=0)return exact-start;const later=all.findIndex(b=>Date.parse(b.datetime)>target);return (later>=0?later-1:all.length)-start};
 const shown=bars[Math.min(bars.length-1,Math.max(0,hover?.index??bars.length-1))];
 const change=(shown.close/shown.open-1)*100;
 const xy=(ev:ReactPointerEvent<SVGSVGElement>)=>{const rect=ev.currentTarget.getBoundingClientRect();return {x:(ev.clientX-rect.left)*W/rect.width,y:(ev.clientY-rect.top)*H/rect.height}};
 function point(ev:ReactPointerEvent<SVGSVGElement>){
   const p=xy(ev);if(p.x<L||p.x>R||p.y<T||p.y>B)return null;
   const index=Math.min(bars.length-1,Math.max(0,Math.floor((p.x-L)*bars.length/plotWidth)));
   return {index,price:inverse(top-(p.y-T)*delta/(B-T)),x:p.x};
 }
 function pan(value:number){setOffset(Math.max(0,Math.min(Math.max(0,all.length-12),value)))}
 function zoom(factor:number){setCount(v=>Math.max(12,Math.min(Math.max(12,all.length),Math.round(v*factor))))}
 function reset(){setOffset(0);setCount(90);setHover(null);setPriceScale(1);setPriceShift(0)}
 function selectTool(t:Tool){setTool(t);setAnchor(null);setSecond(null)}
 function add(d:Drawing){setDrawings(v=>[...v.slice(-49),d]);setAnchor(null);setSecond(null)}
 function pointerDown(ev:ReactPointerEvent<SVGSVGElement>){
   const pos=xy(ev);if(pos.x>R&&pos.y>=T&&pos.y<=B){axisDrag.current={y:pos.y,scale:priceScale};ev.currentTarget.setPointerCapture(ev.pointerId);return}
   const p=point(ev);if(!p)return;
   if(tool!=="cursor"){
     const bar=bars[p.index];const prices=[bar.open,bar.high,bar.low,bar.close];const price=snap?prices.reduce((a,b)=>Math.abs(a-p.price)<=Math.abs(b-p.price)?a:b):p.price;
     if(!Number.isFinite(price)||price<=0)return;
     const a={date:bar.datetime,price};
     if(tool==="level"||tool==="vertical"||tool==="ray"){add({kind:tool,a});return}
     if(tool==="position"&&anchor){if(!second){if(a.price!==anchor.price)setSecond(a);return}if((a.price-anchor.price)*(second.price-anchor.price)<0)add({kind:tool,a:anchor,b:second,c:a});return}
     if(anchor)add({kind:tool,a:anchor,b:a});else setAnchor(a);
     return;
   }
   drag.current={x:p.x,offset};ev.currentTarget.setPointerCapture(ev.pointerId);
 }
 function pointerMove(ev:ReactPointerEvent<SVGSVGElement>){
   if(axisDrag.current){setPriceScale(Math.max(.25,Math.min(5,axisDrag.current.scale*Math.exp((xy(ev).y-axisDrag.current.y)/180))));return}
   const p=point(ev);if(!p){setHover(null);return}
   setHover({index:p.index,price:p.price});
   if(drag.current)pan(drag.current.offset+Math.round((p.x-drag.current.x)*bars.length/plotWidth));
 }
 function download(content:string,type:string,name:string){
   const url=URL.createObjectURL(new Blob([content],{type}));const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 const path=(values:(number|null)[],scale:(v:number)=>number)=>values.slice(start,end).map((v,i)=>v==null?"":(i===0||values[start+i-1]==null?"M":"L")+x(i)+","+scale(v)).join(" ");
 const line=bars.map((b,i)=>(i?"L":"M")+x(i)+","+y(b.close)).join(" ");
 const levels=showTrade&&signal?[{p:signal.entry,label:"ENTRY",color:"#38bdf8"},{p:signal.entry_limit,label:"LIMIT",color:"#38bdf8"},{p:signal.stop,label:"SL",color:"#fb7185"},...signal.targets.map((t,i)=>({p:t.price,label:"TP"+(i+1),color:"#34d399"}))]:[];
 const button="rounded-md border border-border bg-bg px-2.5 py-1.5 text-[11px] font-medium transition hover:border-gold/60";
 const toggle=(on:boolean)=>button+(on?" border-gold/50 text-gold":" text-muted");
 return <div className={expanded?"fixed inset-2 z-[60] overflow-auto rounded-xl border border-border bg-panel p-4 shadow-2xl sm:inset-8":"space-y-2"} onKeyDown={ev=>{if((ev.target as HTMLElement).tagName==="SELECT")return;if(ev.key==="Escape"){setExpanded(false);selectTool("cursor")}if(ev.key==="Delete"){setDrawings(v=>v.slice(0,-1));setAnchor(null);setSecond(null)}if(ev.key==="ArrowLeft"){ev.preventDefault();pan(offset+5)}if(ev.key==="ArrowRight"){ev.preventDefault();pan(offset-5)}if(ev.key==="+"){zoom(.75)}if(ev.key==="-"){zoom(1.35)}}}>
 <div className="flex flex-wrap items-center gap-1.5 border-b border-border pb-2"><select aria-label="Chart style" value={kind} onChange={e=>setKind(e.target.value as typeof kind)} className={button}><option value="candle">Candles</option><option value="line">Line</option><option value="area">Area</option><option value="ohlc">OHLC bars</option><option value="heikin">Heikin Ashi</option></select><button className={toggle(sma)} onClick={()=>setSma(!sma)}>SMA 20</button><button className={toggle(ema)} onClick={()=>setEma(!ema)}>EMA 50</button><button className={toggle(showRsi)} onClick={()=>setRsi(!showRsi)}>RSI 14</button><button className={toggle(ema200)} onClick={()=>setEma200(!ema200)}>EMA 200</button><button className={toggle(band)} onClick={()=>setBand(!band)}>BB 20</button><button className={toggle(showAtr)} onClick={()=>setAtr(!showAtr)}>ATR 14</button><button className={toggle(grid)} onClick={()=>setGrid(!grid)}>Grid</button><button className={toggle(showCrosshair)} onClick={()=>setCrosshair(!showCrosshair)}>Crosshair</button><button className={toggle(log)} onClick={()=>setLog(!log)}>Log</button><button className={toggle(showZones)} onClick={()=>setZones(!showZones)}>Arrays</button><button className={toggle(showTargets)} onClick={()=>setTargets(!showTargets)}>Liquidity</button><button className={toggle(showStructure)} onClick={()=>setStructure(!showStructure)}>Structure</button><button className={toggle(showTrade)} onClick={()=>setTrade(!showTrade)}>Entry / SL / TP</button><button className={button} onClick={()=>setExpanded(!expanded)}>{expanded?"Exit full screen":"Expand"}</button></div>
 <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]"><span className="font-mono text-muted">{shown.datetime.replace("T"," ").slice(0,16)} · O {fmt(shown.open)} H {fmt(shown.high)} L {fmt(shown.low)} C {fmt(shown.close)} <span className={change>=0?"text-positive":"text-negative"}>{change>=0?"+":""}{change.toFixed(2)}%</span></span><span className="text-muted">{showAtr&&`ATR 14 (simple) ${series.atr[start+Math.min(bars.length-1,Math.max(0,hover?.index??bars.length-1))]?.toFixed(2)??"—"} · `}{kind==="heikin"?"Heikin Ashi display · raw OHLC above · ":""}{data.bars.length} completed · {partial?`${partial.samples} live observations (provisional)`:"no forming candle"}</span></div>
 <div className="flex flex-col gap-2 sm:flex-row"><div className="flex shrink-0 flex-wrap gap-1 sm:w-12 sm:flex-col" aria-label="Drawing tools">{tools.map(t=><button key={t.id} title={t.name} aria-label={t.name} aria-pressed={tool===t.id} onClick={()=>selectTool(t.id)} className={toggle(tool===t.id)}>{t.icon}</button>)}<button title="Snap drawing to nearest OHLC" className={toggle(snap)} onClick={()=>setSnap(!snap)}>Snap</button><button title="Hide or show drawings" className={toggle(hideDrawings)} onClick={()=>setHideDrawings(!hideDrawings)}>Hide</button><button title="Undo drawing" className={button} onClick={()=>{setDrawings(v=>v.slice(0,-1));setAnchor(null);setSecond(null)}}>Undo</button><button title="Clear drawings" className={button} onClick={()=>{setDrawings([]);setAnchor(null);setSecond(null)}}>Clear</button></div>
 <div className="min-w-0 flex-1 rounded-lg border border-border bg-bg/70">
 <svg ref={svg} viewBox={`0 0 ${W} ${H}`} tabIndex={0} role="img" aria-label="Interactive price chart. Drag to pan; use arrow keys, plus and minus to navigate." className="block w-full touch-none select-none outline-none focus:ring-1 focus:ring-gold" style={{cursor:tool==="cursor"?"crosshair":"cell",background:mt5?"#131722":undefined,color:mt5?"#b2b5be":undefined}} onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={()=>{drag.current=null;axisDrag.current=null}} onPointerCancel={()=>{drag.current=null;axisDrag.current=null}} onPointerLeave={()=>{drag.current=null;axisDrag.current=null;setHover(null)}}>
 <defs><clipPath id={`plot-${uid}`}><rect x={L} y={T} width={R-L} height={B-T}/></clipPath><linearGradient id={`area-${uid}`} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#38bdf8" stopOpacity=".25"/><stop offset="100%" stopColor="#38bdf8" stopOpacity="0"/></linearGradient></defs>
 {[0,.125,.25,.375,.5,.625,.75,.875,1].map(f=>{const p=inverse(bot+delta*f);return <g key={f}>{grid&&<line x1={L} x2={R} y1={y(p)} y2={y(p)} stroke="currentColor" opacity={mt5?".13":".075"}/>}<text x={R+9} y={y(p)+4} fill="currentColor" opacity=".6" fontSize="11">{fmt(p)}</text></g>})}
 {bars.map((b,i)=>i%Math.max(1,Math.floor(bars.length/7))===0?<g key={b.datetime}>{grid&&<line x1={x(i)} x2={x(i)} y1={T} y2={B} stroke="currentColor" opacity={mt5?".13":".06"}/>}<text x={x(i)} y={B+16} fontSize="10" fill="currentColor" opacity=".65" textAnchor="middle">{b.datetime.slice(5,/^(M[0-9]|H[0-9]|\d+[mh])/.test(frame)?16:10).replace("T"," ")}</text></g>:null)}
 <g clipPath={`url(#plot-${uid})`}>
 {showZones&&zones.map((z,i)=>{const left=z.date<first?L:Math.max(L,x(Math.max(0,bars.findIndex(b=>b.datetime>=z.date))));return <rect key={i} x={left} y={y(z.high)} width={Math.max(0,R-left)} height={Math.max(1,y(z.low)-y(z.high))} fill={z.side>0?"#2dd4bf":"#f87171"} opacity=".12"><title>{z.kind} · {z.status}</title></rect>})}
 {showTargets&&targets.map((t,i)=><g key={i}><line x1={L} x2={R} y1={y(t.level)} y2={y(t.level)} stroke="#fbbf24" strokeDasharray="4 5"/><text x={R-8} y={y(t.level)-5} fill="#fbbf24" textAnchor="end" fontSize="10">LQ {fmt(t.level)}</text></g>)}
 {kind==="candle"||kind==="heikin"||kind==="ohlc"?displayBars.map((b,i)=>{const c=b.close>=b.open?(mt5?"#26a69a":"#22c7a0"):(mt5?"#ef5350":"#f05c73");const live=partial?.datetime===b.datetime;return <g key={b.datetime}><line x1={x(i)} x2={x(i)} y1={y(b.high)} y2={y(b.low)} stroke={c} strokeWidth={mt5?1.2:1}/>{kind==="ohlc"?<><line x1={x(i)-w/2} x2={x(i)} y1={y(b.open)} y2={y(b.open)} stroke={c}/><line x1={x(i)} x2={x(i)+w/2} y1={y(b.close)} y2={y(b.close)} stroke={c}/></>:<rect x={x(i)-w/2} y={y(Math.max(b.open,b.close))} width={w} height={Math.max(1,Math.abs(y(b.open)-y(b.close)))} fill={c} stroke={live?"#e5e7eb":c} strokeDasharray={live?"2 2":undefined} fillOpacity={live ? .65 : 1}/>}{live&&<title>Forming candle from observed samples, not confirmed OHLC</title>}</g>}):<>{kind==="area"&&<path d={line+" L"+x(bars.length-1)+","+B+" L"+x(0)+","+B+" Z"} fill={`url(#area-${uid})`}/>}<path d={line} stroke="#38bdf8" strokeWidth="2" fill="none"/></>}
 {sma&&<path d={path(series.sma,y)} fill="none" stroke="#fbbf24" strokeWidth="1.5"/>}{ema&&<path d={path(series.ema,y)} fill="none" stroke="#a78bfa" strokeWidth="1.5"/>}{ema200&&<path d={path(series.ema200,y)} fill="none" stroke="#fb923c" strokeWidth="1.6"/>}{band&&<><path d={path(series.bands.map(v=>v?.upper??null),y)} fill="none" stroke="#60a5fa" strokeWidth="1.2"/><path d={path(series.bands.map(v=>v?.lower??null),y)} fill="none" stroke="#60a5fa" strokeWidth="1.2"/></>}
 {showStructure&&data.structure.filter(s=>s.date>=first&&s.date<=last).map((s,i)=>{const j=bars.findIndex(b=>b.datetime===s.date);return j<0?null:<g key={i}><circle cx={x(j)} cy={y(s.level)} r="3" fill="#fbbf24"/><text x={x(j)+5} y={y(s.level)-5} fill="currentColor" fontSize="10">{s.kind}</text></g>})}
 {levels.map(v=><g key={v.label}><line x1={L} x2={R} y1={y(v.p)} y2={y(v.p)} stroke={v.color} strokeDasharray="6 3"/><text x={L+5} y={y(v.p)-4} fill={v.color} fontSize="11">{v.label} {fmt(v.p)}</text></g>)}
 {!hideDrawings&&drawings.map((d,i)=>{const ax=x(indexFor(d.a.date)),ay=y(d.a.price),bx=d.b?x(indexFor(d.b.date)):ax,by=d.b?y(d.b.price):ay;
 const lo=Math.min(ax,bx),width=Math.max(1,Math.abs(bx-ax)),upper=Math.min(ay,by),height=Math.max(1,Math.abs(ay-by));
 if(d.kind==="level"||d.kind==="ray")return <g key={i}><line x1={d.kind==="ray"?ax:L} x2={R} y1={ay} y2={ay} stroke="#60a5fa"/><text x={Math.max(L, d.kind==="ray"?ax:L)+5} y={ay-4} fill="#60a5fa" fontSize="10">{fmt(d.a.price)}</text></g>;
 if(d.kind==="vertical")return <line key={i} x1={ax} x2={ax} y1={T} y2={B} stroke="#60a5fa" strokeDasharray="4 3"/>;
 if(d.kind==="trend"&&d.b)return <line key={i} x1={ax} y1={ay} x2={bx} y2={by} stroke="#a78bfa" strokeWidth="2"/>;
 if(d.kind==="fib"&&d.b)return <g key={i}>{[0,.236,.382,.5,.618,.705,.786,1].map(f=>{const p=d.a.price+(d.b!.price-d.a.price)*f;return <g key={f}><line x1={lo} x2={R} y1={y(p)} y2={y(p)} stroke="#a78bfa" opacity=".7"/><text x={lo+5} y={y(p)-3} fontSize="10" fill="#a78bfa">{f} · {fmt(p)}</text></g>})}</g>;
 if(d.kind==="box")return <rect key={i} x={lo} y={upper} width={width} height={height} fill="#60a5fa" fillOpacity=".13" stroke="#60a5fa"/>;
 if(d.kind==="measure"&&d.b){const move=d.b.price-d.a.price;return <g key={i}><rect x={lo} y={upper} width={width} height={height} fill="#38bdf8" fillOpacity=".14" stroke="#38bdf8"/><text x={lo+5} y={upper+13} fontSize="11" fill="#38bdf8">{fmt(move)} · {(100*move/d.a.price).toFixed(2)}% · {Math.abs(indexFor(d.b.date)-indexFor(d.a.date))} bars</text></g>}
 if(d.kind==="position"&&d.b&&d.c){const cy=y(d.c.price),right=Math.max(ax+40,bx,x(indexFor(d.c.date))),left=Math.min(ax,bx,x(indexFor(d.c.date)));const rr=Math.abs(d.c.price-d.a.price)/Math.abs(d.b.price-d.a.price);return <g key={i}><rect x={left} y={Math.min(ay,cy)} width={right-left} height={Math.abs(cy-ay)} fill="#26a69a" fillOpacity=".20" stroke="#26a69a"/><rect x={left} y={Math.min(ay,by)} width={right-left} height={Math.abs(by-ay)} fill="#ef5350" fillOpacity=".18" stroke="#ef5350"/><line x1={left} x2={right} y1={ay} y2={ay} stroke="#b2b5be"/><text x={left+4} y={ay-4} fontSize="11" fill="#e2e8f0">R:R {rr.toFixed(2)} · entry {fmt(d.a.price)}</text><text x={left+4} y={by-4} fontSize="10" fill="#ef5350">SL {fmt(d.b.price)}</text><text x={left+4} y={cy-4} fontSize="10" fill="#26a69a">TP {fmt(d.c.price)}</text></g>}
 return null})}
 {anchor&&<circle cx={x(indexFor(anchor.date))} cy={y(anchor.price)} r="5" fill="#a78bfa"/>}{second&&<circle cx={x(indexFor(second.date))} cy={y(second.price)} r="5" fill="#ef5350"/>}
 {activeQuote!==null&&<g><line x1={L} x2={R} y1={y(activeQuote)} y2={y(activeQuote)} stroke="#34d399" strokeDasharray="6 3"/><text x={R-8} y={y(activeQuote)-5} textAnchor="end" fill="#34d399" fontSize="11">{quoteLabel} {fmt(activeQuote)}</text></g>}
 <line x1={L} x2={R} y1={y(lastClose)} y2={y(lastClose)} stroke="#38bdf8" strokeDasharray="2 5" opacity=".65"/>
 {hover&&showCrosshair&&<g><line x1={x(Math.min(hover.index,bars.length-1))} x2={x(Math.min(hover.index,bars.length-1))} y1={T} y2={B} stroke="currentColor" opacity=".5" strokeDasharray="3 3"/><line x1={L} x2={R} y1={y(hover.price)} y2={y(hover.price)} stroke="currentColor" opacity=".5" strokeDasharray="3 3"/></g>}
 </g>
 <rect x={R+1} y={y(lastClose)-9} width="99" height="18" rx="3" fill="#0e7490"/><text x={R+7} y={y(lastClose)+4} fontSize="11" fill="white">{fmt(lastClose)}</text>
 {hover&&showCrosshair&&<g><rect x={R+1} y={y(hover.price)-9} width="99" height="18" rx="3" fill="#475569"/><text x={R+7} y={y(hover.price)+4} fontSize="11" fill="white">{fmt(hover.price)}</text></g>}
 {showRsi&&<g><text x={L} y="478" fill="currentColor" fontSize="10" opacity=".7">RSI 14 (simple)</text>{[30,70].map(v=><line key={v} x1={L} x2={R} y1={510-v*.35} y2={510-v*.35} stroke="#a78bfa" strokeDasharray="3 3" opacity=".5"/>)}<path d={path(series.rsi,v=>510-v*.35)} fill="none" stroke="#a78bfa" strokeWidth="1.5"/></g>}
 </svg></div></div>
 <div className="flex flex-wrap items-center gap-1.5"><button className={button} onClick={()=>pan(offset+Math.max(1,Math.round(count/4)))}>← Older</button><button className={button} onClick={()=>pan(offset-Math.max(1,Math.round(count/4)))}>Newer →</button><button className={button} onClick={()=>zoom(.7)}>＋ Zoom</button><button className={button} onClick={()=>zoom(1.4)}>− Zoom</button><button className={button} onClick={reset}>Reset / live</button><button className={button} title="Shift price scale higher" onClick={()=>setPriceShift(v=>Math.min(3,v+.12))}>↑ Price</button><button className={button} title="Shift price scale lower" onClick={()=>setPriceShift(v=>Math.max(-3,v-.12))}>↓ Price</button><button className={button} onClick={()=>{setPriceScale(1);setPriceShift(0)}}>Auto scale</button><button className={button} onClick={()=>download(["datetime,open,high,low,close",...bars.filter(b=>b.datetime!==partial?.datetime).map(b=>[b.datetime,b.open,b.high,b.low,b.close].join(","))].join("\n"),"text/csv",data.asset+"-"+frame+".csv")}>CSV</button><button className={button} onClick={()=>{if(svg.current){const copy=svg.current.cloneNode(true) as SVGSVGElement;copy.setAttribute("xmlns","http://www.w3.org/2000/svg");copy.setAttribute("color",getComputedStyle(svg.current).color);download(new XMLSerializer().serializeToString(copy),"image/svg+xml",data.asset+"-"+frame+".svg")}}}>SVG</button><label className="ml-auto text-[11px] text-muted">History <select value={count} onChange={e=>setCount(Number(e.target.value))} className={button}>{[...new Set([30,60,90,180,360,all.length,count])].filter(n=>n>=12).sort((a,b)=>a-b).map(n=><option key={n} value={n}>{n} bars</option>)}</select></label></div>
 <p className="text-[11px] text-muted">{tool==="position"?(second?"Choose target opposite the stop.":anchor?"Choose stop-loss.":"Choose entry.") : anchor?"Choose second point to complete drawing.":tool!=="cursor"?"Click chart to place drawing.":"Drag to pan · focus chart and scroll to zoom · drag right price axis to scale · arrow keys / + / −."} {partial?"Forming candle is provisional (first observed price, sampled highs/lows); confirmed provider history replaces it. Excluded from CSV and training.":"Completed provider candles only."} No broker execution; drawings are saved locally per instrument and timeframe. Position planner excludes fees and slippage.</p>
 </div>
}
