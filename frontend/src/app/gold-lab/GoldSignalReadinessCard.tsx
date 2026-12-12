"use client";
import {useCallback,useEffect,useState} from "react";
import {createClient} from "@/lib/supabase/client";

const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
type Preview={action:"BUY"|"SELL";model:string;policy_id:string;
 entry:number;stop_loss:number;take_profit:number;estimated_net_rr:number;
 quote_at:string;expires_at:string;reason:string;basis:string};
type Shadow={state:string;decision:string;expected_observed_net_r?:number|null;context_samples?:number;trained_at?:string;note?:string};
type Spread={samples:number;median_bps:number|null;maximum_bps:number|null;actual_fill_verified:boolean;basis:string};
type Signal={action:"BUY"|"SELL"|"WAIT";reason:string;preview:Preview|null;
 model_outcomes?:number;model_distinct_days?:number;
 model_mean_net_r?:number|null;model_drift?:string;
 checks?:Record<string,boolean>;real_orders:boolean;research_only:boolean;
 execution:string;methodology?:string;adaptive_shadow?:Shadow;observed_quote_spreads?:Spread|null};
const fmt=(n:number|null|undefined)=>n==null?"—":n.toLocaleString(undefined,{maximumFractionDigits:3});
const human=(s:string)=>s.replaceAll("_"," ");
const names:Record<string,string>={
 paper_outcomes_100:"At least 100 virtual outcomes",
 paper_distinct_days_20:"At least 20 observed days",
 positive_model_net_r:"Positive observed mean net R",
 model_evidence_gate:"Prospective signal evidence gate",
 native_bar_spreads_measured:"Native history spread coverage",
 fresh_bid_ask:"Current bid/ask quote",
 news_guard_clear:"News guard clear",
 calendar_reviewed_open:"Operator-reviewed market session open",
 real_fill_costs_verified:"Executable fill costs independently checked",
 independent_live_broker_validation:"Independent live broker validation",
 explicit_live_order_approval:"Explicit separate live authorization"
};
export default function GoldSignalReadinessCard(){
 const [signal,setSignal]=useState<Signal|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 const load=useCallback(async()=>{
  setBusy(true);
  try{
   const {data:{session}}=await createClient().auth.getSession();
   if(!session)throw Error("Administrator sign-in required");
   const r=await fetch(BASE+"/api/broker-data/admin/gold-signal-readiness",{
    headers:{Authorization:"Bearer "+session.access_token},cache:"no-store"});
   if(!r.ok)throw Error("Could not load Gold signal evidence ("+r.status+")");
   setSignal(await r.json() as Signal);setError("");
  }catch(e){setError(e instanceof Error?e.message:"Signal check unavailable")}
  finally{setBusy(false)}
 },[]);
 useEffect(()=>{const timer=setTimeout(()=>void load(),0);return()=>clearTimeout(timer)},[load]);
 return <section className="space-y-3 rounded-xl border border-border bg-panel p-4">
  <div className="flex flex-wrap justify-between gap-2">
   <div><h2 className="text-lg font-semibold">Gold entry, exit &amp; live-readiness checks</h2>
    <p className="text-xs text-muted">BUY / SELL / WAIT is a guarded research view, not a live order.</p></div>
   <button type="button" className="rounded-lg border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-40" disabled={busy}
    onClick={()=>void load()}>{busy?"Checking…":"Refresh current evidence"}</button>
  </div>
  {error&&<p role="alert" className="text-xs text-gold">{error}</p>}
  {signal&&<>
   <div className="rounded-lg border border-border bg-bg/60 p-3">
    <p className="text-[11px] text-muted uppercase tracking-wider">Current research action</p>
    <p className="mt-1 text-2xl font-semibold">{signal.action}</p>
    <p className="text-xs text-muted">{human(signal.reason)} · broker execution disabled</p>
    {signal.preview&&<div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
     <p>Entry reference<strong className="block text-base">{fmt(signal.preview.entry)}</strong></p>
     <p>Stop loss<strong className="block text-base">{fmt(signal.preview.stop_loss)}</strong></p>
     <p>Take profit<strong className="block text-base">{fmt(signal.preview.take_profit)}</strong></p>
     <p>Estimated net R:R<strong className="block text-base">{fmt(signal.preview.estimated_net_rr)}</strong></p>
     <p className="col-span-2 sm:col-span-4 text-muted">Quote {signal.preview.quote_at} · expires {signal.preview.expires_at}. Levels describe a sampled-quote research scenario only.</p>
    </div>}
   </div>
   {signal.adaptive_shadow&&<div className="rounded-lg border border-border p-3 text-xs">
    <p className="font-semibold">Adaptive model shadow vote (no trading impact)</p>
    <p className="mt-1">{human(signal.adaptive_shadow.state)} · {human(signal.adaptive_shadow.decision)} · training-context samples {signal.adaptive_shadow.context_samples??0} · learned net reward {fmt(signal.adaptive_shadow.expected_observed_net_r)}R.</p>
    <p className="mt-1 text-muted">{signal.adaptive_shadow.note??"Waiting for a frozen model and a new independent research setup."}</p>
   </div>}
   {signal.observed_quote_spreads&&<div className="rounded-lg border border-border p-3 text-xs">
    <p className="font-semibold">Observed native quote-spread samples</p>
    <p className="mt-1">{signal.observed_quote_spreads.samples} independent hourly observations · median {fmt(signal.observed_quote_spreads.median_bps)} basis points · maximum {fmt(signal.observed_quote_spreads.maximum_bps)} basis points.</p>
    <p className="mt-1 text-muted">Sampled bid/ask prices only—not verified trade fills and never substituted for missing historical bar spreads.</p>
   </div>}
   {signal.checks&&<><p className="text-sm font-semibold">Evidence required before any supervised pilot</p>
    <div className="grid gap-2 sm:grid-cols-2">{Object.entries(names).map(([key,title])=><div key={key} className="flex items-start gap-2 text-xs">
     <span aria-label={signal.checks?.[key]?"confirmed":"not confirmed"} className="font-mono">{signal.checks?.[key]?"✓":"—"}</span><span>{title}</span>
    </div>)}</div></>}
   <p className="text-xs text-muted">Virtual model: {signal.model_outcomes??0} outcomes across {signal.model_distinct_days??0} days · mean net {fmt(signal.model_mean_net_r)}R · {human(signal.model_drift??"awaiting_evidence")}. Real-money trading remains OFF.</p>
   <p className="text-[11px] text-muted">{signal.methodology??"No verified research signal available."}</p>
  </>}
 </section>;
}
