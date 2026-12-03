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
type TelegramStatus={enabled:boolean;token_configured:boolean;chat_configured:boolean;valid_configuration:boolean;recent:{asset:string;status:string;created_at:string;finished_at:string|null;error_code:string|null;payload:{direction?:string;entry?:number;stop?:number;targets?:{price:number;rr:number}[]}}[]};

type NasdaqEvidence={policy:string;attempts:number;target_wins:number;unknown:number;distinct_days:number;target_rate:number|null;wilson_lower:number|null;known_net_r:number;recent_pass:boolean;eligible:boolean;pending:number;outbound_enabled:boolean;state:string};
function NasdaqValidation(){
 const [data,setData]=useState<NasdaqEvidence|null>(null),[error,setError]=useState("");
 const load=()=>{setError("");adminRequest("/api/telegram/admin/nasdaq-validation").then(setData).catch(()=>setError("Evidence unavailable"))};
 const pct=(v:number|null|undefined)=>v==null?"—":(100*v).toFixed(1)+"%";
 return <section className="space-y-3 rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">Nasdaq hourly signal validation</h2><p className="text-xs text-muted">QQQ proxy, exact hourly price-first research policy. One frozen non-overlapping attempt at a time. No broker fills or guaranteed accuracy.</p><button className="rounded border border-border px-3 py-2 text-xs" onClick={load}>Read prospective evidence</button>{data&&<div className="grid gap-2 text-sm sm:grid-cols-2"><p>Attempts: {data.attempts}/100 · {data.pending} pending</p><p>Distinct days: {data.distinct_days}/20</p><p>Target wins: {data.target_wins} · unknown: {data.unknown}</p><p>Observed target rate: {pct(data.target_rate)}</p><p>Wilson lower bound: {pct(data.wilson_lower)} (80% required)</p><p>Known modeled net R: {data.known_net_r.toFixed(2)}</p><p>Recent gate: {data.recent_pass?"passed":"not met"}</p><p>Outbound: {data.eligible&&data.outbound_enabled?"research gate met; live checks required":"withheld"}</p></div>}<p role="status" className="text-xs text-muted">{error}</p></section>
}
function TelegramControls(){
 const [state,setState]=useState<TelegramStatus|null>(null);
 const [busy,setBusy]=useState(false);
 const [notice,setNotice]=useState("");
 async function reload(){setState(await adminRequest("/api/telegram/admin/status"))}
 useEffect(()=>{let active=true;adminRequest("/api/telegram/admin/status").then(v=>{if(active)setState(v)}).catch(()=>{if(active)setNotice("Telegram status unavailable.")});return()=>{active=false}},[]);
 async function test(){
   setBusy(true);setNotice("");
   try {
      const r=await adminRequest("/api/telegram/admin/test",{});
      setNotice(r.status==="sent"?"Test message sent. Check your Telegram destination.":r.status==="duplicate"?"Test already sent this UTC hour.":("Test: "+r.status+(r.error_code?" · "+r.error_code:"")));
      await reload();
   }catch{setNotice("Unable to confirm delivery. Check the delivery journal before retrying.")}
   finally{setBusy(false)}
 }
 return <section className="rounded border border-border bg-panel p-4 space-y-3">
 <h2 className="font-display text-lg">Telegram opportunity alerts</h2>
 <p className="text-xs text-muted">Research-only price-action alerts. Configure credentials in Render, not the browser. Enable alerts only after receiving a test message. Current checks run on the hourly workflow, not a continuous tick feed.</p>
 <div className="rounded border border-border p-3 text-sm space-y-1"><p>Automatic alerts: {state?state.enabled?"Enabled":"Disabled":"Unknown"}</p><p>Bot token: {state?.token_configured?"Configured":"Missing or unavailable"}</p><p>Destination chat: {state?.chat_configured?"Configured":"Missing or unavailable"}</p><p>Configuration format: {state?.valid_configuration?"Valid":"Not ready"}</p></div>
 <p className="text-xs text-muted">Render variables: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_ALERTS_ENABLED. A format check does not authenticate the bot.</p>
 <div className="flex flex-wrap gap-2"><button type="button" disabled={busy||!state?.valid_configuration} onClick={()=>void test()} className="rounded bg-gold px-3 py-2 text-sm text-bg disabled:opacity-50">Send test message</button><button type="button" disabled={busy} onClick={()=>{setBusy(true);reload().catch(()=>setNotice("Unable to load status")).finally(()=>setBusy(false))}} className="rounded border border-border px-3 py-2 text-sm disabled:opacity-50">Refresh status</button></div>
 <p role="status" className="text-xs text-muted">{notice}</p><h3 className="text-sm font-medium">Recent delivery attempts</h3>
 {!state?.recent.length?<p className="text-xs text-muted">No delivery attempts recorded.</p>:<div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{["Asset","Created (UTC)","Status","Entry / SL","TPs","Diagnostic"].map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead><tbody>{state.recent.map((r,i)=><tr key={r.created_at+r.asset+i} className="border-t border-border"><td className="p-2">{r.asset==="NQ"?"QQQ proxy":r.asset}</td><td>{r.created_at}</td><td>{r.status}</td><td>{r.payload.entry??"—"} / {r.payload.stop??"—"}</td><td>{r.payload.targets?.map(t=>t.price).join(" · ")??"—"}</td><td>{r.error_code??"—"}</td></tr>)}</tbody></table></div>}
 <p className="text-xs text-muted">Uncertain deliveries are not retried automatically; this prioritizes avoiding duplicate alerts over guaranteed delivery. A sending record without confirmation requires review.</p></section>
}

type Lifecycle={configured:boolean;enabled:boolean;signals:{signal_key:string;asset:string;status:string;updated_at:string;state:{signal:{instrument:string;direction:string;entry:number;entry_limit:number;stop:number;targets:{price:number}[]};entry_seen:boolean;targets_hit:number;events:{code:string;at:string;price:number|null}[]}}[]};
function LifecycleControls(){
 const [data,setData]=useState<Lifecycle|null>(null);
 const [busy,setBusy]=useState(false);
 const [notice,setNotice]=useState("");
 useEffect(()=>{let active=true;adminRequest("/api/telegram/admin/lifecycle").then(r=>{if(active)setData(r)}).catch(()=>{if(active)setNotice("Lifecycle status unavailable")});return()=>{active=false}},[]);
 async function action(register:boolean){
   setBusy(true);setNotice("");
   try{
     if(register){const r=await adminRequest("/api/telegram/admin/register-webhook",{});setNotice("Webhook: "+r.status)}
     setData(await adminRequest("/api/telegram/admin/lifecycle"));
   }catch{setNotice("Unable to confirm action")}
   finally{setBusy(false)}
 }
 return <section className="space-y-3 rounded border border-border bg-panel p-4"><h2 className="font-display text-lg">Telegram lifecycle & commands</h2><p className="text-xs text-muted">Track entry-zone touches, TP milestones, stop levels, break-even review, expiry and ambiguous coverage. These are observations, not confirmed fills. Optional digests: TELEGRAM_REPORTS_ENABLED=true. Private-chat commands require a numeric personal chat ID and TELEGRAM_WEBHOOK_SECRET (32+ URL-safe characters).</p><div className="flex flex-wrap gap-2"><button disabled={busy||!data?.configured} onClick={()=>void action(true)} className="rounded border border-gold px-3 py-2 text-xs text-gold">Register private-chat commands</button><button disabled={busy} onClick={()=>void action(false)} className="rounded border border-border px-3 py-2 text-xs">Refresh lifecycle</button></div><p role="status" className="text-xs text-muted">{notice}</p><p className="text-xs text-muted">Commands: /signals, /bias, /performance, /status. Registration replaces the webhook for this bot and discards pending updates. Only the configured private chat may request data.</p>{!data?.signals.length?<p className="text-xs text-muted">No confirmed-delivery lifecycle records for the current destination.</p>:data.signals.map(r=><details key={r.signal_key} className="rounded border border-border p-3"><summary className="cursor-pointer text-sm">{r.state.signal.instrument} · {r.state.signal.direction} · {r.status.replace(/_/g," ")}</summary><p className="mt-2 text-xs">Reference {r.state.signal.entry} · Entry limit {r.state.signal.entry_limit} · SL {r.state.signal.stop} · {r.state.targets_hit}/{r.state.signal.targets.length} targets observed</p>{r.state.events.map((ev,i)=><p key={i} className="mt-1 text-xs text-muted">{ev.at} · {ev.code.replace(/_/g," ")} {ev.price??""}</p>)}<p className="mt-1 text-xs text-muted">Updated {r.updated_at}</p></details>)}</section>
}
type ShadowStatus={asset:string;revision:number;selected_cohort:string|null;previous_cohort:string|null;candidates:{id:string;observation_date:string;eligible:boolean}[];shadow_output:{direction:string;as_of:string}|null};
function ShadowControls(){
 const [asset,setAsset]=useState("XAUUSD");
 const [state,setState]=useState<ShadowStatus|null>(null);
 const [chosen,setChosen]=useState("");
 const [note,setNote]=useState("");
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState("");
 useEffect(()=>{let active=true;fetch(BASE+"/api/lab/shadow-model?asset="+asset,{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Unavailable");return r.json()}).then(r=>{if(active)setState(r)}).catch(()=>{if(active)setMessage("Shadow registry unavailable")});return()=>{active=false}},[asset]);
 async function submit(operation:"select"|"rollback"){
   if(!state||state.asset!==asset||note.trim().length<8)return;
   setBusy(true);setMessage("");
   try {
      await adminRequest("/api/lab/admin/shadow-model/"+asset,{operation,cohort_id:operation==="select"?chosen:null,note,expected_revision:state.revision});
      const r=await fetch(BASE+"/api/lab/shadow-model?asset="+asset,{cache:"no-store"});if(!r.ok)throw Error("Unavailable");
      setState(await r.json());setChosen("");setNote("");setMessage("Review recorded. Production policy unchanged.");
   }catch(e){setMessage(e instanceof Error?e.message:"Review failed")}
   finally{setBusy(false)}
 }
 return <section className="space-y-3 rounded-xl border border-border bg-panel p-4"><h2 className="font-display text-lg">Evidence-gated shadow model registry</h2><p className="text-xs text-muted">Research selection only. Requires positive cost-adjusted independent forward results against baseline, adequate exposure and drawdown gate. No live promotion.</p><select aria-label="Shadow model asset" className="rounded border border-border bg-bg p-2 text-xs" value={asset} disabled={busy} onChange={e=>{setAsset(e.target.value);setState(null);setChosen("");setNote("")}}><option value="XAUUSD">Gold</option><option value="NQ">QQQ proxy</option></select><p className="text-xs">Selected: {state?.selected_cohort??"None"} · Revision {state?.revision??0}</p><p className="text-xs text-muted">Research output: {state?.shadow_output?state.shadow_output.direction+" · "+state.shadow_output.as_of:"Unavailable or not selected"}</p><select aria-label="Eligible frozen cohort" className="block w-full rounded border border-border bg-bg p-2 text-xs" value={chosen} onChange={e=>setChosen(e.target.value)}><option value="">Choose eligible cohort</option>{state?.candidates.filter(r=>r.eligible).map(r=><option key={r.id} value={r.id}>{r.observation_date} · {r.id.slice(0,8)}</option>)}</select><input aria-label="Review note" value={note} maxLength={500} onChange={e=>setNote(e.target.value)} placeholder="Independent review note (8+ characters)" className="w-full rounded border border-border bg-bg p-2 text-sm"/><div className="flex gap-2"><button disabled={busy||!state||!chosen||note.trim().length<8} onClick={()=>void submit("select")} className="rounded bg-gold px-3 py-2 text-xs text-bg disabled:opacity-40">Select shadow model</button><button disabled={busy||!state?.selected_cohort||note.trim().length<8} onClick={()=>void submit("rollback")} className="rounded border border-border px-3 py-2 text-xs disabled:opacity-40">Rollback selection</button></div><p role="status" className="text-xs text-muted">{message}</p></section>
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
 <TelegramControls/><NasdaqValidation/>
 <LifecycleControls/>
 <ShadowControls/>
 <section className="rounded border border-border bg-panel p-4 space-y-3"><h2 className="font-display text-lg">Sourced economic expectations</h2><p className="text-xs text-muted">Release time is entered in your local timezone. Record the expectation before publication; actuals only after release.</p>
 {Object.entries(event).map(([k,v])=><label className="block text-sm" key={k}>{k.replace(/_/g," ")}<input type={k==="release_at"?"datetime-local":k==="expected"?"number":"text"} step={k==="expected"?"any":undefined} className="block w-full rounded border border-border bg-bg px-2 py-2" value={v} onChange={e=>setEvent({...event,[k]:e.target.value})}/></label>)}
 <button disabled={busy} onClick={()=>submit("expectation")} className="rounded bg-gold text-bg p-2">Record expectation</button>
 <h3 className="text-sm">Record released actual</h3>{Object.entries(actual).map(([k,v])=><label className="block text-sm" key={k}>{k.replace(/_/g," ")}<input type={k==="actual"?"number":"text"} step={k==="actual"?"any":undefined} className="block w-full rounded border border-border bg-bg px-2 py-2" value={v} onChange={e=>setActual({...actual,[k]:e.target.value})}/></label>)}
 <button disabled={busy} onClick={()=>submit("actual")} className="rounded bg-gold text-bg p-2">Record actual</button><p role="status" className="text-sm text-muted">{message}</p></section></div>
}
