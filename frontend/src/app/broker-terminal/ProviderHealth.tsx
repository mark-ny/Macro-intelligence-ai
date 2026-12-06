"use client";
import {useState} from "react";
import {createClient} from "@/lib/supabase/client";
type Health={state:string;samples:number;states?:Record<string,number>;failed_refresh_samples?:number;days:{date:string;samples:{state:string;refresh_failed:boolean;observed_at:string}[]}[]};
type Quality={daily_discrepancy?:{state:string;date?:string;difference_pct?:number;broker_close?:number;spot_close?:number}};
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const label=(s:string)=>s.replace(/_/g," ");
export default function ProviderHealth({provider}:{provider:"tickerall"|"marginpad"}){
 const [report,setReport]=useState<Health|null>(null),[quality,setQuality]=useState<Quality|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 async function load(){
  setBusy(true);setError("");
  try{const {data:{session}}=await createClient().auth.getSession();if(!session)throw Error("Administrator session required");
   const get=async(path:string)=>{const response=await fetch(BASE+"/api/broker-data/admin/"+path,{headers:{Authorization:"Bearer "+session.access_token},cache:"no-store"});if(!response.ok)throw Error("Provider report unavailable ("+response.status+")");return response.json()};
   setReport(await get("provider-health?provider="+provider) as Health);
   if(provider==="tickerall")setQuality(await get("provider-quality") as Quality);
  }catch(e){setError(e instanceof Error?e.message:"Provider report unavailable")}finally{setBusy(false)}
 }
 const d=quality?.daily_discrepancy;
 return <section className="rounded-xl border border-border bg-panel p-4 space-y-3"><div className="flex flex-wrap justify-between gap-2"><div><h2 className="font-semibold">Provider reliability evidence</h2><p className="text-xs text-muted">Scheduled samples, not continuous uptime. Missing hours are unobserved.</p></div><button className="rounded border border-border px-3 py-2 text-xs" disabled={busy} onClick={()=>void load()}>{busy?"Loading…":"Load health history"}</button></div>
 {error&&<p role="alert" className="text-xs text-negative">{error}</p>}
 {report&&<><p className="text-sm">{report.samples} sampled hours · {report.failed_refresh_samples??0} failed refresh samples · {label(report.state)}</p><div className="flex flex-wrap gap-2">{Object.entries(report.states??{}).map(([s,n])=><span key={s} className="rounded border border-border px-2 py-1 text-xs">{label(s)}: {n}</span>)}</div><div className="max-h-64 overflow-y-auto">{report.days.map(day=><div key={day.date} className="flex items-center gap-2 border-t border-border py-2 text-xs"><span className="w-24 shrink-0 font-mono">{day.date}</span><div className="flex flex-wrap gap-1">{day.samples.map(sample=><span key={sample.observed_at} title={sample.observed_at+" · "+label(sample.state)} className={"h-3 w-3 rounded-sm border "+(sample.refresh_failed?"border-negative bg-negative/30":"border-border bg-gold/30")}/>)}</div><span className="ml-auto text-muted">{day.samples.length}/24</span></div>)}</div></>}
 {d&&<div className="rounded-lg border border-border p-3 text-xs"><p className="font-medium">Gold independent reference comparison · {label(d.state)}</p>{d.difference_pct!==undefined&&<p className="mt-1 font-mono">{d.date} · broker {d.broker_close} · spot {d.spot_close} · difference {d.difference_pct.toFixed(3)}%</p>}<p className="mt-1 text-muted">Date-matched completed daily references only. Not synchronized closes or a substitute feed.</p></div>}
 </section>
}
