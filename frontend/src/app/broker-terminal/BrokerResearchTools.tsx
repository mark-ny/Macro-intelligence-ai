"use client";
import {useState} from "react";
import {createClient} from "@/lib/supabase/client";
import {PriceChart} from "../ict-workspace/PriceChart";
import type {IctWorkspace} from "@/lib/apiClient";

type Frame="M15"|"H1"|"H4";
type Coverage={bars:number;discontinuities:number;latest_completed_age_seconds:number|null;state:string;recent_gaps:{after:string;before:string;possible_missing_intervals:number}[]};
type Replay={symbol:string;timeframe:Frame;cursor:string;bars:IctWorkspace["bars"];coverage:Coverage};
type Synchronized={symbol:string;cursor:string;frames:Record<Frame,Replay>;methodology:string};
type Sizing={lots:number;planned_loss_usd:number;risk_budget_usd:number;notional_usd:number;direction:string};
const base=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const field="w-full rounded border border-border bg-bg p-2 text-sm";
const btn="rounded border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-50";
const fields=[["equity","USD equity"],["risk_pct","Risk % (max 2)"],["entry","Entry price"],["stop","Stop price"],["contract_size","Contract units per lot"],["lot_step","Lot increment"],["min_lot","Minimum lot"],["max_lot","Maximum lot"],["cost_per_lot","Estimated round-trip costs USD/lot"]] as const;
async function api<T>(path:string,body?:object):Promise<T>{
 const {data:{session}}=await createClient().auth.getSession();
 if(!session)throw Error("Administrator sign-in required");
 const r=await fetch(base+"/api/broker-data/admin/"+path,{cache:"no-store",method:body?"POST":"GET",headers:{Authorization:"Bearer "+session.access_token,...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})});
 if(!r.ok)throw Error("Research request rejected ("+r.status+")");
 return r.json();
}
export default function BrokerResearchTools({symbol}:{symbol:string}){
 const [inputs,setInputs]=useState<Record<string,string>>({risk_pct:"0.5"});
 const [confirmed,setConfirmed]=useState(false),[sizing,setSizing]=useState<Sizing|null>(null);
 const [frame,setFrame]=useState<Frame>("M15"),[cursor,setCursor]=useState(""),[replay,setReplay]=useState<Replay|null>(null),[coverage,setCoverage]=useState<Coverage|null>(null),[sync,setSync]=useState<Synchronized|null>(null);
 const [busy,setBusy]=useState(false),[notice,setNotice]=useState("");
 async function execute(kind:"size"|"coverage"|"replay"|"repair"|"sync",nextCursor?:string){
  setBusy(true);setNotice("");
  try{
   if(kind==="size"){
    setSizing(null);
    if(!confirmed||fields.some(([k])=>!(inputs[k]??"").trim()))throw Error("Supply every field and verify the USD contract specifications.");
    setSizing(await api<Sizing>("position-size",{...Object.fromEntries(fields.map(([k])=>[k,Number(inputs[k])])),confirmed_usd_specs:true}));
   }else{
    const q=new URLSearchParams({symbol,timeframe:frame});
    if(kind==="coverage"){setCoverage(null);setCoverage(await api<Coverage>("coverage?"+q));}
    else if(kind==="repair"){const result=await api<{state:string;recovered_intervals?:number;expected_intervals?:number}>("repair-gap?"+q,{});setNotice("Gap repair: "+result.state+(result.expected_intervals===undefined?"":" · "+result.recovered_intervals+"/"+result.expected_intervals+" intervals"));setCoverage(await api<Coverage>("coverage?"+q));}
    else{const date=new Date(nextCursor??cursor+"Z");if(!Number.isFinite(date.getTime()))throw Error("Enter a UTC replay time");if(date.getTime()>Date.now())throw Error("Replay cannot advance into the future.");q.set("cursor",date.toISOString());if(kind==="sync"){setSync(await api<Synchronized>("synchronized-replay?"+q));setReplay(null);}else{setReplay(await api<Replay>("replay?"+q));setSync(null);}}
   }
  }catch(e){setNotice(e instanceof Error?e.message:"Request failed");}finally{setBusy(false);}
 }
 const step=frame==="M15"?900000:frame==="H1"?3600000:14400000;
 return <section className="space-y-4 rounded-xl border border-border bg-panel p-4">
  <h2 className="text-lg font-semibold">Risk, feed quality & historical replay</h2>
  <p className="text-xs text-muted">Private research. No order placement. Broker contract specifications are supplied and verified by you, not fetched automatically. USD-quoted instrument and USD account only.</p>
  <h3 className="text-sm font-semibold">Position sizing</h3>
  <div className="grid gap-2 sm:grid-cols-3">{fields.map(([k,label])=><label key={k} className="text-xs text-muted">{label}<input className={field} type="number" step="any" value={inputs[k]??""} onChange={e=>{setInputs(v=>({...v,[k]:e.target.value}));setSizing(null);setConfirmed(false);}}/></label>)}</div>
  <label className="flex gap-2 text-xs"><input type="checkbox" checked={confirmed} onChange={e=>{setConfirmed(e.target.checked);setSizing(null);}}/>I verified contract units, lot limits, USD account/quote and estimated costs with my broker.</label>
  <button className={btn} disabled={busy||!confirmed} onClick={()=>void execute("size")}>Calculate hypothetical lots</button>
  {sizing&&<div className="grid grid-cols-2 gap-2 text-sm md:grid-cols-4">{[["Lots",sizing.lots],["Planned loss USD",sizing.planned_loss_usd],["Risk budget USD",sizing.risk_budget_usd],["Notional USD",sizing.notional_usd]].map(([label,value])=><div key={label} className="rounded border border-border p-2"><p className="text-xs text-muted">{label}</p><p className="font-mono">{value}</p></div>)}</div>}
  <p className="text-xs text-muted">Sizing is not a margin or execution check. Gaps, slippage and other costs can exceed planned loss.</p>
  <h3 className="border-t border-border pt-3 text-sm font-semibold">Data continuity and causal replay</h3>
  <div className="flex flex-wrap items-end gap-2"><label className="text-xs">Timeframe<select className={field} value={frame} onChange={e=>{setFrame(e.target.value as Frame);setReplay(null);setCoverage(null);}}>{["M15","H1","H4"].map(f=><option key={f}>{f}</option>)}</select></label><button className={btn} disabled={!symbol||busy} onClick={()=>void execute("coverage")}>Check recent coverage</button><button className={btn} disabled={!symbol||busy} onClick={()=>void execute("repair")}>Repair one short gap</button><label className="text-xs">Replay cursor (UTC)<input type="datetime-local" className={field} value={cursor} onChange={e=>{setCursor(e.target.value);setReplay(null);setSync(null);}}/></label><button className={btn} disabled={!symbol||!cursor||busy} onClick={()=>void execute("replay")}>Load replay</button><button className={btn} disabled={!symbol||!cursor||busy} onClick={()=>void execute("sync")}>Load synchronized M15 / H1 / H4</button></div>
  {coverage&&<div className="text-xs"><p>{coverage.bars} bars · {coverage.discontinuities} discontinuities · {coverage.state} · latest age {coverage.latest_completed_age_seconds===null?"unknown":Math.round(coverage.latest_completed_age_seconds/60)+" min"}</p><p className="text-muted">Session calendar not verified: closures may be normal. No synthetic bars.</p>{coverage.recent_gaps.slice(-5).map(g=><p key={g.after}>{g.after} → {g.before} ({g.possible_missing_intervals} possible missing intervals)</p>)}</div>}
  {replay&&<div><div className="flex items-center gap-2"><button className={btn} disabled={busy} onClick={()=>void execute("replay",new Date(new Date(replay.cursor).getTime()-step).toISOString())}>Previous bar</button><button className={btn} disabled={busy} onClick={()=>void execute("replay",new Date(new Date(replay.cursor).getTime()+step).toISOString())}>Next bar</button><p className="text-xs text-muted">{replay.cursor} · {replay.bars.length} visible bars</p></div><PriceChart key={replay.timeframe} frame={replay.timeframe} data={{asset:replay.symbol,bars:replay.bars,zones:[],targets:[],structure:[]}}/><p className="text-xs text-muted">Only completed candles through the cursor are returned; historical data may have been revised by the provider.</p></div>}
  {sync&&<div className="space-y-3"><div className="flex flex-wrap items-center gap-2"><button className={btn} disabled={busy} onClick={()=>void execute("sync",new Date(new Date(sync.cursor).getTime()-900000).toISOString())}>Previous 15m</button><button className={btn} disabled={busy} onClick={()=>void execute("sync",new Date(new Date(sync.cursor).getTime()+900000).toISOString())}>Next 15m</button><p className="text-xs text-muted">Shared UTC cursor {sync.cursor}</p></div>{(["M15","H1","H4"] as const).map(f=><div key={f} className="rounded border border-border p-2"><p className="text-xs text-muted">{f} · {sync.frames[f].bars.length} completed bars · {sync.frames[f].coverage.discontinuities} discontinuities</p><PriceChart frame={f} data={{asset:sync.symbol,bars:sync.frames[f].bars,zones:[],targets:[],structure:[]}}/></div>)}<p className="text-xs text-muted">{sync.methodology}</p></div>}
  <p role="status" className="text-xs text-muted">{notice}</p>
 </section>
}
