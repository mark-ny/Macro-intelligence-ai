"use client";
import {useState} from "react";
import {createClient} from "@/lib/supabase/client";

const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
type Cohort={
 policy_id:string;events:number;known_market_outcomes:number;distinct_days:number;
 unknown_coverage:number;operational_exits:number;wins:number;positive_pnl:number;
 mean_net_r:number|null;recent_mean_net_r:number|null;prior_mean_net_r:number|null;
 drift:string;research_review_ready:boolean;next_step:string;last_outcome_at:string;
 exit_reasons:Record<string,number>;
 contexts:{model:string;side:string;regime:string;outcomes:number;mean_net_r:number}[];
};
type Review={version:string;as_of:string;state:string;terminal_events:number;
 policies:Cohort[];minimum_market_outcomes_for_review:number;minimum_distinct_days_for_review:number;
 paper_only:boolean;retrained:boolean;automatic_promotion:boolean;methodology:string};
const human=(v:string)=>v.replaceAll("_"," ");
export default function GoldPaperLearningCard(){
 const [report,setReport]=useState<Review|null>(null);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 async function load(){
  setBusy(true);setError("");
  try{
   const {data:{session}}=await createClient().auth.getSession();
   if(!session)throw new Error("Sign in as administrator");
   const response=await fetch(BASE+"/api/broker-data/admin/paper/learning-review",{
    cache:"no-store",headers:{Authorization:"Bearer "+session.access_token}});
   if(!response.ok)throw new Error("Learning review unavailable ("+response.status+")");
   setReport(await response.json() as Review);
  }catch(e){setError(e instanceof Error?e.message:"Could not retrieve report")}
  finally{setBusy(false)}
 }
 return <section className="rounded-xl border border-border bg-panel p-4 space-y-3">
  <div className="flex flex-wrap items-center justify-between gap-2">
   <div><h2 className="text-lg font-semibold">Trade experience &amp; mistake review</h2>
    <p className="text-xs text-muted">What autonomous paper trades taught us; separate from live signals and frozen model promotion.</p></div>
   <button type="button" disabled={busy} onClick={()=>void load()} className="rounded-lg border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-40">{busy?"Reviewing…":"Review paper learning"}</button>
  </div>
  {error&&<p role="alert" className="text-xs text-gold">{error}</p>}
  {report&&<><p className="text-xs text-muted">Checked {report.as_of} · {report.terminal_events} terminal virtual events · {report.retrained?"Training completed":"No retraining triggered"} · automatic promotion disabled.</p>
   {report.policies.length===0?<p className="text-sm text-muted">No completed, policy-linked virtual trade outcomes available yet. Research remains in data collection.</p>:report.policies.map(c=><article key={c.policy_id} className="rounded-lg border border-border p-3 space-y-2">
    <p className="text-sm font-semibold break-all">Policy {c.policy_id}</p>
    <div className="grid grid-cols-2 gap-2 md:grid-cols-4 text-xs">
     <div>Known market outcomes <strong className="block text-base">{c.known_market_outcomes}</strong></div>
     <div>Distinct days <strong className="block text-base">{c.distinct_days}</strong></div>
     <div>Mean simulated net R <strong className="block text-base">{c.mean_net_r?.toFixed(3)??"—"}</strong></div>
     <div>Quote gaps <strong className="block text-base">{c.unknown_coverage}</strong></div>
    </div>
    <p className="text-xs text-muted">Targets reached: {c.wins} · positive P&amp;L outcomes: {c.positive_pnl} · operator/risk exits: {c.operational_exits}. Loss and exit categories: {Object.entries(c.exit_reasons).map(([k,n])=>human(k)+": "+n).join(" · ")||"None"}.</p>
    <p className="text-xs">Research action: <strong>{human(c.next_step)}</strong>. {c.research_review_ready?"Enough observed outcomes to review a retraining experiment—not approval to change the trading model.":"Collect at least "+report.minimum_market_outcomes_for_review+" market outcomes over "+report.minimum_distinct_days_for_review+" distinct days for retraining review."}</p>
    <p className="text-xs text-muted">Recent 20 mean R: {c.recent_mean_net_r?.toFixed(3)??"—"} · prior 20: {c.prior_mean_net_r?.toFixed(3)??"—"} · drift: {human(c.drift)}. These are observed simulated outcomes, not predictive confidence.</p>
    {c.contexts.length>0&&<details className="text-xs"><summary className="cursor-pointer">Observed strategy / direction / regime outcomes</summary><div className="mt-2 space-y-1">{c.contexts.map((x,i)=><p key={i}>{human(x.model)} · {x.side==="1"?"long":x.side==="-1"?"short":x.side} · {human(x.regime)} · {x.outcomes} outcomes · {x.mean_net_r.toFixed(3)} mean R</p>)}</div></details>}
   </article>)}
   <p className="text-[11px] text-muted">{report.methodology}</p>
  </>}
 </section>;
}
