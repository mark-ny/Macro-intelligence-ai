"use client";
import {useState} from "react";
import type {IctWorkspace} from "@/lib/apiClient";

export function PriceChart({data}:{data:IctWorkspace}){
 const [windowSize,setWindowSize]=useState(60);
 const [showZones,setShowZones]=useState(true);
 const [showTargets,setShowTargets]=useState(true);
 const [selected,setSelected]=useState<string|null>(null);
 const bars=data.bars.slice(-windowSize);
 if(!bars.length)return <p className="text-sm text-muted">No completed bars available.</p>;
 const first=bars[0].datetime,last=bars[bars.length-1].datetime;
 const zones=data.zones.filter(z=>z.date<=last&&z.status!=="invalidated"&&z.status!=="filled").slice(-6);
 const targets=data.targets.slice(0,5);
 const low=Math.min(...bars.map(b=>b.low),...(showTargets?targets.map(t=>t.level):[]),...(showZones?zones.map(z=>z.low):[]));
 const high=Math.max(...bars.map(b=>b.high),...(showTargets?targets.map(t=>t.level):[]),...(showZones?zones.map(z=>z.high):[]));
 const span=Math.max(high-low,Math.abs(high)*.0001);
 const y=(v:number)=>18+300*(high+span*.03-v)/(span*1.06);
 const x=(i:number)=>35+(i+.5)*715/bars.length;
 const candleWidth=Math.max(2,Math.min(12,715/bars.length*.68));
 const selectedBar=bars.find(b=>b.datetime===selected)??bars[bars.length-1];
 return <div className="space-y-3">
 <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
 <label>History <select className="ml-2 rounded border border-border bg-bg p-1 text-ink" value={windowSize} onChange={e=>setWindowSize(Number(e.target.value))}><option value={30}>30 sessions</option><option value={60}>60 sessions</option><option value={90}>90 sessions</option></select></label>
 <label><input type="checkbox" checked={showZones} onChange={e=>setShowZones(e.target.checked)}/> Imbalance / OB</label>
 <label><input type="checkbox" checked={showTargets} onChange={e=>setShowTargets(e.target.checked)}/> Liquidity</label>
 </div>
 <p aria-live="polite" className="text-xs text-muted">{selectedBar.datetime} · O {selectedBar.open.toFixed(2)} · H {selectedBar.high.toFixed(2)} · L {selectedBar.low.toFixed(2)} · C {selectedBar.close.toFixed(2)}</p>
 <div className="overflow-x-auto"><svg viewBox="0 0 850 355" role="img" aria-label="Completed daily price candles with market structure, liquidity and imbalance overlays" className="min-w-[620px] w-full">
 {[0,.25,.5,.75,1].map(f=>{const p=low+span*f;return <g key={f}><line x1="30" x2="750" y1={y(p)} y2={y(p)} stroke="currentColor" opacity=".13"/><text x="760" y={y(p)+3} fontSize="10" fill="currentColor">{p.toFixed(2)}</text></g>})}
 {showZones&&zones.map((z,i)=>{const idx=bars.findIndex(b=>b.datetime>=z.date);const start=z.date<first?30:idx>=0?x(idx):750;return <rect key={i} x={start} y={y(z.high)} width={Math.max(0,750-start)} height={Math.max(1,y(z.low)-y(z.high))} fill={z.side>0?"#16a34a":"#dc2626"} opacity=".13"><title>{z.kind} · {z.status} · {z.low}–{z.high}</title></rect>})}
 {showTargets&&targets.map((t,i)=><g key={i}><line x1="30" x2="750" y1={y(t.level)} y2={y(t.level)} stroke="#d4a84f" strokeDasharray="5 4"/><text x="760" y={y(t.level)+3} fill="#d4a84f" fontSize="9">{t.level.toFixed(2)} LQ</text></g>)}
 {bars.map((b,i)=>{const color=b.close>=b.open?"#16a34a":"#dc2626";return <g key={b.datetime} onClick={()=>setSelected(b.datetime)} onMouseEnter={()=>setSelected(b.datetime)}><rect x={x(i)-715/bars.length/2} y="12" width={715/bars.length} height="315" fill="transparent"/><line x1={x(i)} x2={x(i)} y1={y(b.high)} y2={y(b.low)} stroke={color}/><rect x={x(i)-candleWidth/2} width={candleWidth} y={y(Math.max(b.open,b.close))} height={Math.max(1,Math.abs(y(b.open)-y(b.close)))} fill={color}/><title>{b.datetime} close {b.close}</title></g>})}
 {data.structure.filter(s=>s.date>=first&&s.date<=last).map((s,i)=>{const idx=bars.findIndex(b=>b.datetime===s.date);if(idx<0)return null;return <g key={i}><circle cx={x(idx)} cy={y(s.level)} r="3" fill="#d4a84f"/><text x={x(idx)+4} y={y(s.level)-5} fill="currentColor" fontSize="10">{s.kind}</text></g>})}
 <text x="35" y="346" fill="currentColor" fontSize="10">{first}</text><text x="700" y="346" fill="currentColor" fontSize="10">{last}</text>
 </svg></div>
 <p className="text-xs text-muted">Select a candle to inspect OHLC. Shaded areas are active heuristic arrays; dashed lines are mapped liquidity, not verified orders. Chart uses completed daily observations.</p>
 </div>
}
