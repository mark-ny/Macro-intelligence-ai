"use client";
import {useEffect,useState} from "react";
import {createClient} from "@/lib/supabase/client";
import type {DataStatus} from "@/lib/apiClient";

type Status={checked_at:string;configured:Record<string,boolean>;openrouter_calls_24h:number;openrouter_limit:number;data_status:DataStatus;runs:{run_id:string;attempt:number;result:string;reported_at:string}[]};
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
async function adminRequest(path:string,body?:object){
 const {data:{session}}=await createClient().auth.getSession();
 if(!session)throw new Error("Sign in again");
 const res=await fetch(BASE+path,{method:body?"POST":"GET",headers:{Authorization:"Bearer "+session.access_token,...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})});
 if(!res.ok)throw new Error("Request failed ("+res.status+")");
 return res.json();
}
export function AdminConsole(){
 const [status,setStatus]=useState<Status|null>(null);
 const [message,setMessage]=useState("");
 const [busy,setBusy]=useState(false);
 const [event,setEvent]=useState({event_name:"",release_at:"",unit:"",expected:"",expectation_source:""});
 const [actual,setActual]=useState({id:"",actual:"",actual_source:""});
 useEffect(()=>{let active=true;adminRequest("/api/lab/admin/status").then(v=>{if(active)setStatus(v)}).catch(()=>{if(active)setMessage("Unable to verify admin status.")});return()=>{active=false}},[]);
 async function submit(kind:"expectation"|"actual"){
   setBusy(true);setMessage("");
   try {
    if(kind==="expectation"){
      if(!event.event_name.trim()||!event.expected.trim()||!event.unit.trim()||!event.expectation_source.trim()||!event.release_at)throw new Error("Complete every field");
      const row=await adminRequest("/api/intelligence/expectations",{...event,expected:Number(event.expected),release_at:new Date(event.release_at).toISOString()});
      setActual(a=>({...a,id:row.id}));setMessage("Expectation recorded. Event ID: "+row.id);
    }else{
      if(!/^[0-9a-f-]{36}$/i.test(actual.id)||!actual.actual.trim()||!actual.actual_source.trim())throw new Error("Complete every field");
      await adminRequest("/api/intelligence/expectations/"+actual.id+"/actual",{actual:Number(actual.actual),actual_source:actual.actual_source});setMessage("Actual recorded.");
    }
   }catch(e){setMessage(e instanceof Error?e.message:"Request failed")}finally{setBusy(false)}
 }
 return <div className="space-y-5"><h1 className="font-display text-2xl">Administration</h1>
 <section className="rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">System monitoring</h2>{!status?<p className="text-muted">Status unavailable or loading.</p>:<>
 <p className="text-xs text-muted">Checked {status.checked_at} · OpenRouter {status.openrouter_calls_24h}/{status.openrouter_limit} rolling requests</p>
 {Object.entries(status.configured).map(([k,v])=><p key={k} className="text-sm">{k}: {v?"Configured":"Missing"}</p>)}
 <p className="mt-2 text-xs text-muted">Configuration flags do not prove provider authentication. Set credentials in Render; never in this page.</p>
 <h3 className="mt-3 text-sm">Refresh reports</h3>{status.runs.map(r=><p key={r.run_id+r.attempt} className="text-sm">{r.reported_at}: {r.result} · run {r.run_id} / {r.attempt}</p>)}
 <h3 className="mt-3 text-sm">Data sources</h3>{status.data_status.sources.map(s=><p key={s.source} className="text-xs">{s.source}: {s.state} · {s.as_of??"Missing"}</p>)}</>}</section>
 <section className="rounded border border-border bg-panel p-4 space-y-3"><h2 className="font-display text-lg">Sourced economic expectations</h2><p className="text-xs text-muted">Release time is entered in your local timezone. Record the expectation before publication; actuals only after release.</p>
 {Object.entries(event).map(([k,v])=><label className="block text-sm" key={k}>{k.replace(/_/g," ")}<input type={k==="release_at"?"datetime-local":k==="expected"?"number":"text"} step={k==="expected"?"any":undefined} className="block w-full rounded border border-border bg-bg px-2 py-2" value={v} onChange={e=>setEvent({...event,[k]:e.target.value})}/></label>)}
 <button disabled={busy} onClick={()=>submit("expectation")} className="rounded bg-gold text-bg p-2">Record expectation</button>
 <h3 className="text-sm">Record released actual</h3>{Object.entries(actual).map(([k,v])=><label className="block text-sm" key={k}>{k.replace(/_/g," ")}<input type={k==="actual"?"number":"text"} step={k==="actual"?"any":undefined} className="block w-full rounded border border-border bg-bg px-2 py-2" value={v} onChange={e=>setActual({...actual,[k]:e.target.value})}/></label>)}
 <button disabled={busy} onClick={()=>submit("actual")} className="rounded bg-gold text-bg p-2">Record actual</button><p role="status" className="text-sm text-muted">{message}</p></section></div>
}
