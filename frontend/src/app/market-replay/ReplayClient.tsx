"use client";
import {useState} from "react";
import type {ReplayRange,ReplayStep} from "@/lib/apiClient";
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const num=(v:number|null|undefined)=>v==null?"—":v.toLocaleString(undefined,{maximumFractionDigits:3});
function Chart({data}:{data:ReplayStep}){
 const bars=data.bars??[];
 if(!bars.length)return null;
 const low=Math.min(...bars.map(b=>b.low)),high=Math.max(...bars.map(b=>b.high)),span=Math.max(high-low,high*.0001);
 const x=(i:number)=>20+(i+.5)*730/bars.length;
 const y=(p:number)=>15+(high-p)*250/span;
 const w=Math.max(2,Math.min(10,730/bars.length*.65));
 return <div className="overflow-x-auto"><svg viewBox="0 0 840 295" className="w-full min-w-[540px]" role="img" aria-label="Revealed historical daily candles only">
 {[0,.25,.5,.75,1].map(f=><g key={f}><line x1="20" x2="750" y1={y(low+span*f)} y2={y(low+span*f)} stroke="currentColor" opacity=".15"/><text x="760" y={y(low+span*f)+4} fill="currentColor" fontSize="10">{num(low+span*f)}</text></g>)}
 {bars.map((b,i)=>{const c=b.close>=b.open?"#16a34a":"#dc2626";return <g key={b.datetime}><line x1={x(i)} x2={x(i)} y1={y(b.high)} y2={y(b.low)} stroke={c}/><rect x={x(i)-w/2} y={y(Math.max(b.open,b.close))} width={w} height={Math.max(1,Math.abs(y(b.open)-y(b.close)))} fill={c}/><title>{b.datetime} · O {b.open} · H {b.high} · L {b.low} · C {b.close}</title></g>})}
 {data.analysis?.targets.filter(t=>t.level>=low&&t.level<=high).map((t,i)=><line key={i} x1="20" x2="750" y1={y(t.level)} y2={y(t.level)} stroke="#d4a84f" strokeDasharray="4 3"/>)}
 {data.events?.filter(e=>e.level>=low&&e.level<=high).map((e,i)=>{const idx=bars.findIndex(b=>b.datetime===e.date);return idx<0?null:<g key={i}><circle cx={x(idx)} cy={y(e.level)} r="3" fill="#d4a84f"/><text x={x(idx)+4} y={y(e.level)-5} fontSize="10" fill="currentColor">{e.kind}</text></g>})}
 <text x="20" y="285" fill="currentColor" fontSize="10">{bars[0].datetime}</text><text x="680" y="285" fill="currentColor" fontSize="10">{bars[bars.length-1].datetime}</text>
 </svg></div>
}
export default function ReplayClient({ranges}:{ranges:Record<string,ReplayRange|null>}){
 const [asset,setAsset]=useState("XAUUSD");
 const [start,setStart]=useState(ranges.XAUUSD?.earliest_start??"");
 const [strategy,setStrategy]=useState("structure_target_v1");
 const [data,setData]=useState<ReplayStep|null>(null);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState("");
 const [ended,setEnded]=useState(false);
 const range=ranges[asset];
 async function step(index:number){
    if(!start||loading)return;
    setLoading(true);setError("");
    try{
      const q=new URLSearchParams({asset,start,index:String(index),strategy});
      const res=await fetch(BASE+"/api/lab/replay?"+q.toString(),{cache:"no-store"});
      if(!res.ok)throw new Error("Replay unavailable");
      const r:ReplayStep=await res.json();
      if(r.state==="ready"){setData(r);setEnded(false)}
      else if(r.state==="end"){setEnded(true);setError("No additional completed candles in this replay.")}
      else {setData(null);setError("Insufficient historical warmup. Choose a later start date.")}
    }catch{setError("Unable to load replay. Check the backend and try again.")}
    finally{setLoading(false)}
 }
 function reset(){setData(null);setError("");setEnded(false)}
 const a=data?.analysis,s=data?.simulation;
 const max=range?.max_steps??90;
 return <div className="space-y-4">
 <section className="rounded border border-border bg-panel p-4"><div className="grid gap-3 sm:grid-cols-3">
 <label className="text-xs text-muted">Instrument<select value={asset} disabled={loading} onChange={e=>{setAsset(e.target.value);setStart(ranges[e.target.value]?.earliest_start??"");reset()}} className="mt-1 block w-full rounded border border-border bg-bg p-2 text-sm text-ink"><option value="XAUUSD">Gold (spot)</option><option value="NQ">Nasdaq (QQQ proxy)</option></select></label>
 <label className="text-xs text-muted">Start date<input type="date" value={start} min={range?.earliest_start??undefined} max={range?.latest??undefined} disabled={loading} onChange={e=>{setStart(e.target.value);reset()}} className="mt-1 block w-full rounded border border-border bg-bg p-2 text-sm text-ink"/></label>
 <label className="text-xs text-muted">Simulation strategy<select value={strategy} disabled={loading} onChange={e=>{setStrategy(e.target.value);reset()}} className="mt-1 block w-full rounded border border-border bg-bg p-2 text-sm text-ink"><option value="structure_target_v1">Structure → liquidity</option><option value="scaled_exit_v1">Scaled exit</option><option value="displacement_v1">Displacement</option></select></label>
 </div><p className="mt-3 text-xs text-muted">{range?.observations??0} stored completed observations · Up to {max} daily steps · Start dates without a candle advance to the first available session.</p>
 <div className="mt-3 flex flex-wrap items-center gap-2"><button type="button" disabled={loading||!range?.earliest_start||!start} onClick={()=>{reset();void step(0)}} className="rounded bg-gold px-3 py-2 text-sm text-bg disabled:opacity-50">Start / restart</button><button type="button" disabled={!data||loading||data.index===0} onClick={()=>void step((data?.index??1)-1)} className="rounded border border-border px-3 py-2 text-sm disabled:opacity-50">Previous</button><button type="button" disabled={!data||loading||ended||data.index>=max-1} onClick={()=>void step((data?.index??0)+1)} className="rounded border border-border px-3 py-2 text-sm disabled:opacity-50">Reveal next candle</button><span aria-live="polite" className="text-xs text-muted">{loading?"Loading…":data?"Step "+(data.index+1)+" / "+max:"Ready"}</span></div>
 {error&&<p role="alert" className="mt-3 text-xs text-negative">{error}</p>}</section>
 {data&&a&&s&&<><section className="space-y-3 rounded border border-border bg-panel p-4"><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-display text-lg">Observed through {data.as_of}</h2><span className="text-gold uppercase">{a.bias}</span></div><Chart data={data}/><p className="text-sm">Decision gate: {a.guard.replace(/_/g," ")} · Score {num(a.score)} · Price coverage {num(a.coverage*100)}%</p><p className="text-xs text-muted">Broken level {num(a.structure?.broken_level)} · Invalidation {num(a.structure?.invalidation)} · Targets {a.targets.map(t=>num(t.level)).join(" · ")||"None"}</p><p className="text-xs text-muted">{data.methodology}</p></section>
 <section className="space-y-3 rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">AI replay journal</h2><p className="text-sm">Realized simulated equity: ${num(s.realized_equity)} · Signals {s.signals} · Cancelled {s.cancelled} · Unresolved {s.unresolved}</p>{s.active&&<div className="rounded border border-border p-3 text-xs">Current {s.active.status}: {s.active.direction} · Entry {num(s.active.entry_price)} · Stop {num(s.active.stop)} · Target {num(s.active.target)}</div>}
 {!s.journal.length?<p className="text-xs text-muted">No closed trade in revealed candles.</p>:<div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{["Thesis date","Direction","Entry","Exit","Net USD","Reason"].map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead><tbody>{s.journal.map((j,i)=><tr key={i} className="border-t border-border"><td className="p-2">{j.generated_at}</td><td>{j.direction}</td><td>{j.entry_date??"—"}</td><td>{j.exit_date??"—"}</td><td>{num(j.net_pnl_usd)}</td><td>{j.reason.replace(/_/g," ")}</td></tr>)}</tbody></table></div>}<p className="text-xs text-muted">Simulation uses next-session opens and conservative daily fills. Previous steps reconstruct the same prefix; no live positions or prospective records are changed.</p></section></>}
 </div>
}
