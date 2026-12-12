"use client";
import {useCallback,useEffect,useState} from "react";
import {createClient} from "@/lib/supabase/client";

const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
type Eval={total:number;scored:number;missing_context:number;comparison:string;
 paper_select:{outcomes:number;mean_net_r:number|null;net_r:number};
 paper_wait:{outcomes:number;mean_net_r:number|null;net_r:number};
 all_recorded_trades:{outcomes:number;mean_net_r:number|null;net_r:number}};
type Review={status:string;training_examples:number;training_updates:number;
 development_examples:number;holdout_examples:number;weight_hash:string;
 previous_weight_hash?:string;weights_changed?:boolean;new_outcomes?:number;new_data?:boolean;
 chronological_holdout:Eval};
type Forward={state:string;observations:number;days:number;
 required_observations:number;required_days:number;evaluation:Eval|null;
 automatic_promotion:boolean};
type Policy={policy_id:string;state:string;observed_outcomes:number;
 distinct_days:number;new_outcomes:number;required_outcomes:number;
 required_days:number;retrain_increment:number;latest_frozen_at:string|null;
 trained_examples:number;weight_hash:string|null;
 historical:Review|null;forward:Forward|null;forward_progress:Forward|null};
type Cycle={version:string;state:string;policies:Policy[];as_of?:string;
 methodology?:string;automatic_promotion:boolean;real_orders:boolean};
const human=(s:string)=>s.replaceAll("_"," ");
const num=(n:number|null|undefined)=>n==null?"—":n.toLocaleString(undefined,{maximumFractionDigits:3});
async function request<T>(route:string,method:"GET"|"POST"="GET"):Promise<T>{
 const {data:{session}}=await createClient().auth.getSession();
 if(!session)throw Error("Administrator sign-in required");
 const response=await fetch(BASE+"/api/broker-data/admin/"+route,{
  method,cache:"no-store",headers:{Authorization:"Bearer "+session.access_token}});
 if(!response.ok)throw Error("Learning service returned "+response.status);
 return response.json() as Promise<T>;
}
export default function GoldAdaptiveCycleCard(){
 const [data,setData]=useState<Cycle|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 const load=useCallback(async()=>{
  try{setData(await request<Cycle>("paper/learning-cycle"));setError("")}
  catch(e){setError(e instanceof Error?e.message:"Cannot load learning cycle")}
 },[]);
 useEffect(()=>{const timer=setTimeout(()=>void load(),0);return()=>clearTimeout(timer)},[load]);
 async function train(){
  setBusy(true);setError("");
  try{
   const r=await request<{state:string;asset_errors?:Record<string,string>}>("paper/learning-cycle/refresh","POST");
   if(r.asset_errors&&Object.keys(r.asset_errors).length)throw Error("Learning check failed: "+Object.values(r.asset_errors).join(", "));
   await load();
  }catch(e){setError(e instanceof Error?e.message:"Learning check failed")}
  finally{setBusy(false)}
 }
 return <section className="space-y-3 rounded-xl border border-border bg-panel p-4">
  <div className="flex flex-wrap items-start justify-between gap-2">
   <div><h2 className="text-lg font-semibold">Continuous Gold learning · adaptive challenger</h2>
    <p className="text-xs text-muted">Scheduled paper-outcome weight updates, separate from daily spot Double Q v2 and native price-only research.</p></div>
   <button type="button" className="rounded-lg border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-40"
    disabled={busy} onClick={()=>void train()}>{busy?"Checking…":"Run research training check"}</button>
  </div>
  {error&&<p className="text-xs text-gold" role="alert">{error}</p>}
  {!data?<p className="text-xs text-muted">Learning review unavailable until the administrator session and backend respond.</p>:<>
   <p className="text-xs text-muted">State: {human(data.state)} · {data.policies.length} recorded policy cohorts · no broker orders or automatic promotion.</p>
   {data.policies.length===0?<p className="text-sm text-muted">No qualifying completed virtual outcomes yet. The scheduled learner will collect them before freezing its first challenger.</p>:data.policies.map(p=><article key={p.policy_id} className="rounded-lg border border-border p-3 space-y-2">
    <p className="break-all text-xs font-semibold">Policy {p.policy_id} · {human(p.state)}</p>
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
     <div className="text-xs">Completed virtual trades<strong className="block text-lg">{p.observed_outcomes}/{p.required_outcomes}</strong></div>
     <div className="text-xs">Distinct trade days<strong className="block text-lg">{p.distinct_days}/{p.required_days}</strong></div>
     <div className="text-xs">New outcomes since freeze<strong className="block text-lg">{p.new_outcomes}/{p.retrain_increment}</strong></div>
     <div className="text-xs">Model weight updates<strong className="block text-lg">{num(p.historical?.training_updates)}</strong></div>
    </div>
    {p.historical?<><p className="text-xs text-muted">Frozen {p.latest_frozen_at} · trained {p.trained_examples} outcomes · {p.historical.development_examples} development / {p.historical.holdout_examples} historical holdout. {p.historical.weights_changed===true?"Weights changed with additional examples.":"No new weight-change claim."}</p>
     <p className="text-xs">Historical holdout — scoreable {p.historical.chronological_holdout.scored}/{p.historical.chronological_holdout.total} · selected virtual outcomes {p.historical.chronological_holdout.paper_select.outcomes}, mean net {num(p.historical.chronological_holdout.paper_select.mean_net_r)}R. Not independent forward profitability.</p>
     <details className="text-xs"><summary className="cursor-pointer">Training audit</summary><p className="mt-1 break-all font-mono">Weight hash {p.weight_hash??"—"}</p></details>
    </>:<p className="text-xs text-muted">First training waits for sufficient real simulated outcomes and distinct trading days.</p>}
    {p.forward_progress&&<p className="text-xs text-muted">Strictly later paper positions: {p.forward_progress.observations}/{p.forward_progress.required_observations} over {p.forward_progress.days}/{p.forward_progress.required_days} days · {human(p.forward_progress.state)}. {p.forward?.state==="review_required"?"Frozen forward research available for manual review.":"Not yet forward-qualified."}</p>}
   </article>)}
   <p className="text-[11px] text-muted">{data.methodology??"Native Gold virtual-trade research only. The selected production policy is unchanged."}</p>
  </>}
 </section>;
}
