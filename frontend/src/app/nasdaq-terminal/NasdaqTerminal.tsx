"use client";
import {useEffect,useState} from "react";
import Link from "next/link";
import {createClient} from "@/lib/supabase/client";
import {PriceChart,type FormingBar} from "../ict-workspace/PriceChart";
import type {IctWorkspace} from "@/lib/apiClient";
const frames=["M1","M5","M15","M30","H1","H4","D1"] as const;
type Frame=typeof frames[number];
type Status={state:string;symbol:string|null;identity?:string;counts:Record<string,{loaded:number;latest:string|null;age_seconds:number|null}>};
type Quote={state:string;price:number|null;as_of?:string;diagnostic?:string};
type LiveChart={quote:Quote;forming:FormingBar|null;sync:{state:string;frame?:string;checked_at?:string;diagnostic?:string}};
type History={symbol:string;frame:Frame;bars:IctWorkspace["bars"]};
type Metrics={candidate_mean_pct?:number|null;valid_steps?:number;exposed_steps?:number;status?:string;learning_audit?:{training_hash:string;replay_training_updates:number;replay_nonzero_weights:number};experience_replay?:{comparison:string};signal_evidence?:{attempts:number;observed_target_rate:number|null;wilson_lower:number|null;state:string}};
type Learning={state:string;history:{id:string;observation_date:string;historical:Metrics;forward:Metrics|null}[];methodology?:string};
type Snapshot={state:string;as_of?:string;scope?:string;values:{btc_fields?:Record<string,number>;btc_long_pct?:number;btc_short_pct?:number;btc_long_usd?:number;btc_short_usd?:number;index_long_usd?:number;index_short_usd?:number;estimated_clusters?:{price:number;side:string;est_notional:number}[]}};
type Derivatives={state:string;frozen_at?:string;snapshots:Record<string,Snapshot>};
type Context={state:string;examples:number;training_examples?:number;reward_learning?:{updates:number;weight_hash:string;holdout_samples:number;exposed:number;mean_net_pct:number|null;methodology:string};scores:Record<string,{samples:number;brier:number|null}>;scope?:string};
type Validation={state:string;policy?:string;attempts:number;target_wins?:number;unknown?:number;distinct_days?:number;target_rate?:number|null;wilson_lower?:number|null;known_net_r?:number;eligible:boolean;pending?:number;recent?:{frozen_at:string;signal:{direction:string;entry:number;entry_limit:number;stop:number;targets:{price:number}[];model:string};outcome:{reason:string;net_r:number|null;target_win:boolean}|null}[]};
type Comparison={state:string;comparisons:Record<string,{samples:number;correlation:number|null;state:string;as_of?:string}>;methodology?:string};
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const panel="rounded-xl border border-border bg-panel p-4";
const btn="rounded border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-40";
const fmt=(n:number|null|undefined)=>n==null?"—":n.toLocaleString(undefined,{maximumFractionDigits:4});
const pct=(n:number|null|undefined)=>n==null?"—":fmt(n*100)+"%";
const label=(s:string)=>s.replace(/_/g," ");
async function request<T>(path:string,method="GET",signal?:AbortSignal):Promise<T>{
 const {data:{session}}=await createClient().auth.getSession();
 if(!session)throw Error("Administrator sign-in required");
 const r=await fetch(BASE+"/api/marginpad/admin/"+path,{method,signal,headers:{Authorization:"Bearer "+session.access_token},cache:"no-store"});
 if(!r.ok){const b=await r.json().catch(()=>({}));throw Error(typeof b.detail==="string"?b.detail:"Request failed ("+r.status+")")}
 return r.json();
}
function Stat({title,value,detail}:{title:string;value:string;detail?:string}){return <div className="rounded border border-border bg-bg p-3"><p className="text-xs text-muted">{title}</p><p className="mt-1 font-mono text-sm">{value}</p>{detail&&<p className="mt-1 text-xs text-muted">{detail}</p>}</div>}
function SnapshotPanel({title,row,children}:{title:string;row?:Snapshot;children:React.ReactNode}){return <div className={panel}><h3 className="font-semibold">{title}</h3><p className="mt-1 text-xs text-muted">{row?label(row.state):"Awaiting snapshot"} · {row?.scope??"No verified observation"} · {row?.as_of??"—"}</p>{children}</div>}
export default function NasdaqTerminal(){
 const [frame,setFrame]=useState<Frame>("M15"),[status,setStatus]=useState<Status|null>(null),[history,setHistory]=useState<History|null>(null),[learning,setLearning]=useState<Learning|null>(null),[derivatives,setDerivatives]=useState<Derivatives|null>(null),[context,setContext]=useState<Context|null>(null),[validation,setValidation]=useState<Validation|null>(null),[comparison,setComparison]=useState<Comparison|null>(null),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[quote,setQuote]=useState<Quote|null>(null),[live,setLive]=useState<{frame:Frame;value:LiveChart}|null>(null);
 useEffect(()=>{
  const ctl=new AbortController();
  let pending=false,lastHistory=0;
  const load=async()=>{if(pending||document.hidden)return;pending=true;
   try{
    const l=await request<LiveChart>("live-chart?frame="+frame,"GET",ctl.signal);
    if(!ctl.signal.aborted){setLive({frame,value:l});setQuote(l.quote)}
    if(Date.now()-lastHistory>=30000){
      const h=await request<History>("candles?frame="+frame,"GET",ctl.signal);
      if(!ctl.signal.aborted){setHistory(h);lastHistory=Date.now()}
    }
   }catch(e){if(!ctl.signal.aborted){setLive(null);setQuote(null);setNotice(e instanceof Error?e.message:"Chart sync unavailable")}}
   finally{pending=false}
  };
  void load();const timer=setInterval(load,10000);document.addEventListener("visibilitychange",load);
  return()=>{ctl.abort();clearInterval(timer);document.removeEventListener("visibilitychange",load)};
 },[frame]);
 useEffect(()=>{
  const ctl=new AbortController();let pending=false;
  const load=async()=>{if(pending||document.hidden)return;pending=true;
   const calls=[request<Status>("status","GET",ctl.signal).then(v=>{if(!ctl.signal.aborted)setStatus(v)}),
    request<Learning>("learning","GET",ctl.signal).then(v=>{if(!ctl.signal.aborted)setLearning(v)}),
    request<Derivatives>("derivatives","GET",ctl.signal).then(v=>{if(!ctl.signal.aborted)setDerivatives(v)}),
    request<Validation>("validation","GET",ctl.signal).then(v=>{if(!ctl.signal.aborted)setValidation(v)}),
    request<Context>("context","GET",ctl.signal).then(v=>{if(!ctl.signal.aborted)setContext(v)})];
   const result=await Promise.allSettled(calls);
   if(!ctl.signal.aborted&&result.some(r=>r.status==="rejected"))setNotice("Some reports are temporarily unavailable; automatic retry enabled.");
   pending=false
  };
  void load();const timer=setInterval(load,90000);document.addEventListener("visibilitychange",load);
  return()=>{ctl.abort();clearInterval(timer);document.removeEventListener("visibilitychange",load)};
 },[]);
 async function run(kind:"recent"|"backfill"|"repair"|"discover"|"learning"|"derivatives"|"context"|"comparison"|"read"|"quote"){
  setBusy(true);setNotice("");
  try{
   if(kind==="recent"||kind==="backfill"||kind==="repair"){
    const r=await request<{state:string;count:number}>("collect?frame="+frame+"&mode="+kind,"POST");setNotice(label(r.state)+" · "+r.count+" provider observations");
   }else if(kind==="discover"){const r=await request<{markets:{symbol:string;asset_class:string}[]}>("discover");setNotice("Catalogue: "+r.markets.map(x=>x.symbol+" "+x.asset_class).join(", "))}
   else if(kind==="learning"){const r=await request<{state:string;asset_errors?:Record<string,string>}>("learning/refresh","POST");setNotice(label(r.state)+(r.asset_errors?" · "+Object.values(r.asset_errors).join(" "):""))}
   else if(kind==="derivatives"){const r=await request<{state:string;asset_errors?:Record<string,string>}>("derivatives/refresh","POST");setNotice(label(r.state)+(r.asset_errors?" · "+Object.values(r.asset_errors).join(" "):""))}
   else if(kind==="context"){setContext(await request<Context>("context"));return}
   else if(kind==="comparison"){setComparison(await request<Comparison>("comparison"));return}
   else if(kind==="quote"){setQuote(await request<Quote>("quote"));return}
   const [s,h,l,d,v]=await Promise.all([request<Status>("status"),request<History>("candles?frame="+frame),request<Learning>("learning"),request<Derivatives>("derivatives"),request<Validation>("validation")]);
   setStatus(s);setHistory(h);setLearning(l);setDerivatives(d);setValidation(v);
  }catch(e){setNotice(e instanceof Error?e.message:"Request failed")}
  finally{setBusy(false)}
 }
 const snapshots=derivatives?.snapshots??{},liq=snapshots.liquidations?.values,position=snapshots["long-short"]?.values;
 const clusters=snapshots.clusters?.values.estimated_clusters??[],max=Math.max(1,...clusters.map(c=>c.est_notional));
 const latest=learning?.history[0],bars=history?.frame===frame?history.bars:[];
 const active=live?.frame===frame?live.value:null;
 return <div className="space-y-4">
 <header className="flex flex-wrap items-end justify-between gap-3 border-b border-border pb-4"><div><p className="text-xs uppercase tracking-widest text-gold">Private / MarginPad / Nasdaq</p><h1 className="text-2xl font-semibold">Nasdaq research terminal</h1><p className="mt-1 text-xs text-muted">NAS100 index reference · not verified CME NQ futures · no broker orders</p></div><div className="flex gap-2"><Link href="/broker-terminal" className={btn}>Gold terminal</Link><Link href="/gold-lab" className={btn}>Gold Academy</Link><Link href="/" className={btn}>Market overview</Link></div></header>
 <section className={panel}><h2 className="font-semibold">Data source and historical coverage</h2><p className="mt-1 text-xs text-muted">Documented NAS100; market catalogue requires an optional server-side key. Last completed candle is not a live bid/ask. Provider is never substituted with QQQ or TickerAll.</p><div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4"><Stat title="Mapping" value={status?.symbol??"Not configured"} detail={status?label(status.state):"Loading"}/>{["M15","H1","H4"].map(f=><Stat key={f} title={f+" stored bars (bounded sample)"} value={fmt(status?.counts[f]?.loaded)} detail={status?.counts[f]?.latest??"No data"}/>)}</div><p className="mt-2 text-xs text-muted">Configuration: MARGINPAD_ENABLED=true · MARGINPAD_NASDAQ_SYMBOL=NAS100. {status?.identity}</p><div className="mt-3 flex flex-wrap gap-2"><button className={btn} disabled={busy} onClick={()=>void run("discover")}>Verify catalogue</button><button className={btn} disabled={busy} onClick={()=>void run("read")}>Refresh dashboard</button><button className={btn} disabled={busy||!status?.symbol} onClick={()=>void run("quote")}>Check provider quote</button></div>{quote&&<p className="mt-2 text-xs text-muted">Provider quote: {fmt(quote.price)} · {label(quote.state)} · {quote.as_of??quote.diagnostic??"—"} (not executable)</p>}<p role="status" className="mt-2 text-xs text-muted">{notice}</p></section>
 <section className={panel}><div className="flex flex-wrap items-center gap-2">{frames.map(f=><button className={btn+(f===frame?" border-gold text-gold":"")} key={f} disabled={busy} onClick={()=>setFrame(f)}>{f}</button>)}</div><PriceChart key={frame} frame={frame} mt5 quoteLabel="SAMPLED INDEX" liveQuote={active?.quote.state==="recent"?active.quote.price:null} forming={active?.forming??null} data={{asset:"NAS100 · MarginPad",bars,zones:[],targets:[],structure:[]}}/><div className="mt-3 flex flex-wrap gap-2">{(["recent","backfill","repair"] as const).map(k=><button className={btn} key={k} disabled={busy||!status?.symbol||status.state.startsWith("disabled")} onClick={()=>void run(k)}>{k==="recent"?"Sync recent candles":k==="backfill"?"Download older page":"Repair short gap"}</button>)}</div><p className="mt-2 text-xs text-muted">{bars.length} stored completed observations. Automatic live display every 10s · completed history refresh every 30s · provider quote sampling, not an exchange tick stream. Forming candles are provisional and never used for training. Sync: {active?.sync.state??"connecting"}. Session discontinuities are not automatically missing bars.</p></section>
 <section className={panel}><div className="flex items-center justify-between gap-2"><h2 className="font-semibold">NAS100 AI academy</h2><button className={btn} disabled={busy} onClick={()=>void run("learning")}>Run learning check</button></div><p className="mt-1 text-xs text-muted">{learning?.methodology??"Dedicated Q learning, experience replay and chronological strategy evolution; separate from Gold and QQQ."}</p><div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4"><Stat title="Model state" value={learning?label(learning.state):"Awaiting report"}/><Stat title="Replay updates" value={fmt(latest?.historical.learning_audit?.replay_training_updates)}/><Stat title="Learned weights" value={fmt(latest?.historical.learning_audit?.replay_nonzero_weights)}/><Stat title="Forward mean per step" value={latest?.forward?.candidate_mean_pct==null?"—":fmt(latest.forward.candidate_mean_pct)+"%"}/></div>{learning?.history.map(h=><p key={h.id} className="mt-2 border-t border-border pt-2 text-xs">{h.observation_date} · {h.forward?label(h.forward.status??"evaluated"):"Collecting forward"} · {h.historical.learning_audit?.training_hash.slice(0,16)??"No training fingerprint"}</p>)}</section>
 <section className={panel}><h2 className="font-semibold">Independent prospective validation</h2><p className="mt-1 text-xs text-muted">Frozen policy-specific attempts; no release of unvalidated signals. 80% lower bound requires 100 resolved outcomes, 20 days, positive modeled net R and passing recent evidence. No guaranteed future results.</p><div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4"><Stat title="Attempts" value={String(validation?.attempts??0)+"/100"}/><Stat title="Target success" value={pct(validation?.target_rate)}/><Stat title="Wilson lower bound" value={pct(validation?.wilson_lower)}/><Stat title="Known modeled net R" value={fmt(validation?.known_net_r)}/></div><p className="mt-2 text-xs text-muted">{validation?label(validation.state):"Awaiting evidence"} · {validation?.unknown??0} unknown · {validation?.distinct_days??0} distinct days · outbound disabled</p>{validation?.recent?.map(r=><div key={r.frozen_at} className="mt-2 rounded border border-border p-2 text-xs"><p>{r.frozen_at} · {label(r.signal.model)} · {r.signal.direction.toUpperCase()} · {r.outcome?label(r.outcome.reason):"Pending"}</p><p className="mt-1 text-muted">Reference {fmt(r.signal.entry)} · Entry limit {fmt(r.signal.entry_limit)} · Stop {fmt(r.signal.stop)} · TP {fmt(r.signal.targets[0]?.price)} · modeled net R {fmt(r.outcome?.net_r)}</p></div>)}</section>
 <section className={panel}><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">Derivatives intelligence · cross-market context</h2><button className={btn} disabled={busy} onClick={()=>void run("derivatives")}>Sample current context</button></div><p className="mt-1 text-xs text-muted">Stored snapshot {derivatives?.frozen_at??"—"}. BTC derivatives do not represent NQ futures positioning. Estimated clusters are models, not observed resting orders.</p></section>
 <div className="grid gap-3 lg:grid-cols-2">
 <SnapshotPanel title="1 · Liquidation monitor" row={snapshots.liquidations}><div className="mt-3 grid grid-cols-2 gap-2"><Stat title="BTC long liquidated USD" value={fmt(liq?.btc_long_usd)}/><Stat title="BTC short liquidated USD" value={fmt(liq?.btc_short_usd)}/><Stat title="Exact NAS100 row long USD" value={fmt(liq?.index_long_usd)}/><Stat title="Exact NAS100 row short USD" value={fmt(liq?.index_short_usd)}/></div></SnapshotPanel>
 <SnapshotPanel title="2 · Open interest" row={snapshots["open-interest"]}>{Object.entries(snapshots["open-interest"]?.values.btc_fields??{}).map(([k,v])=><p className="mt-2 text-sm" key={k}>{k}: {fmt(v)}</p>)}<p className="mt-2 text-xs text-muted">Provider fields retain their original names; no invented unit or missing value.</p></SnapshotPanel>
 <SnapshotPanel title="3 · Funding" row={snapshots.funding}>{Object.entries(snapshots.funding?.values.btc_fields??{}).map(([k,v])=><p key={k} className="mt-2 text-sm">{k}: {fmt(v)}</p>)}</SnapshotPanel>
 <SnapshotPanel title="4 · Long / short positioning" row={snapshots["long-short"]}><div className="mt-3 grid grid-cols-2 gap-2"><Stat title="BTC long accounts" value={position?.btc_long_pct==null?"—":fmt(position.btc_long_pct)+"%"}/><Stat title="BTC short accounts" value={position?.btc_short_pct==null?"—":fmt(position.btc_short_pct)+"%"}/></div></SnapshotPanel>
 <SnapshotPanel title="5 · Estimated BTC liquidation levels" row={snapshots.clusters}><div className="mt-3 max-h-80 space-y-1 overflow-y-auto">{clusters.slice().sort((a,b)=>b.price-a.price).map((c,i)=><div key={i} className="grid grid-cols-[85px_1fr_100px] items-center gap-2 text-[11px]"><span>{fmt(c.price)}</span><div className="h-3 rounded bg-bg"><div className={"h-full rounded "+(c.side==="long_liquidated"?"bg-red-500/70":"bg-emerald-500/70")} style={{width:100*c.est_notional/max+"%"}}/></div><span className="text-right">{fmt(c.est_notional)}</span></div>)}</div><p className="mt-2 text-xs text-muted">Price level / estimated notional USD. Red: long-side, green: short-side. Not an observed order book.</p></SnapshotPanel>
 <section className={panel}><div className="flex flex-wrap gap-2"><h3 className="font-semibold">Context specialist learning</h3><button className={btn} disabled={busy} onClick={()=>void run("context")}>Evaluate context</button></div><p className="mt-2 text-xs text-muted">{context?.scope??"Causal snapshot-to-later NAS100 directional research; no automatic policy promotion."}</p>{context&&<><p className="mt-2 text-sm">{label(context.state)} · {context.examples} matched examples</p>{context.reward_learning&&<p className="mt-2 text-xs text-muted">Context reward updates {context.reward_learning.updates} · held-out mean {fmt(context.reward_learning.mean_net_pct)}% · weight hash {context.reward_learning.weight_hash.slice(0,16)}. {context.reward_learning.methodology}</p>}{Object.entries(context.scores).map(([k,v])=><p className="mt-1 text-xs" key={k}>{label(k)} · holdout {v.samples} · Brier {fmt(v.brier)}</p>)}</>}</section>
 </div>
 <section className={panel}><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">Cross-provider comparison</h2><button className={btn} disabled={busy} onClick={()=>void run("comparison")}>Compare aligned returns</button></div><p className="mt-2 text-xs text-muted">{comparison?.methodology??"Compare only completed matched 15-minute returns. Different instruments are not failover substitutes."}</p>{Object.entries(comparison?.comparisons??{}).map(([k,v])=><p key={k} className="mt-2 text-xs">{label(k)} · {v.samples} matched returns · correlation {fmt(v.correlation)} · {label(v.state)}</p>)}</section>
 </div>
}
