"use client";
import {useState} from "react";
import {createClient} from "@/lib/supabase/client";
import {sanitizeDrawings} from "./chartDrawings";
import type {Drawing} from "./chartDrawings";
import {validStudy} from "./chartStudies";
import type {StudyConfig} from "./chartStudies";
export type ChartTemplate={version:1;style:string;theme:"dark"|"light";studies:StudyConfig[];drawings:Drawing[];scale:"linear"|"log"|"percent"|"indexed";grid:boolean;magnet:boolean};
type Slot={slot:number;name:string;source_key:string;updated_at:string};
const styles=["candles","hollow","bars","line","area","baseline","heikin"];
export function validatedTemplate(raw:unknown):ChartTemplate|null{
 if(!raw||typeof raw!=="object")return null;
 const p=raw as ChartTemplate;
 if(p.version!==1||!styles.includes(p.style)||!["dark","light"].includes(p.theme)||!["linear","log","percent","indexed"].includes(p.scale)||typeof p.grid!=="boolean"||typeof p.magnet!=="boolean"||!Array.isArray(p.studies)||p.studies.length>8||!p.studies.every(validStudy)||!Array.isArray(p.drawings)||p.drawings.length>200)return null;
 const drawings=sanitizeDrawings(p.drawings);if(drawings.length!==p.drawings.length)return null;
 const result:ChartTemplate={version:1,style:p.style,theme:p.theme,scale:p.scale,grid:p.grid,magnet:p.magnet,studies:p.studies.map(s=>({id:s.id,period:s.period,color:s.color,source:s.source,deviation:s.deviation,fast:s.fast,slow:s.slow,signal:s.signal,formula:s.formula,pane:s.pane})),drawings};
 if(new TextEncoder().encode(JSON.stringify(result)).length>60000)return null;
 return result;
}
export default function ChartTemplates({sourceKey,value,onRestore}:{sourceKey:string;value:ChartTemplate;onRestore:(value:ChartTemplate)=>void}){
 const [slots,setSlots]=useState<Slot[]>([]),[slot,setSlot]=useState(1),[name,setName]=useState("My chart"),[busy,setBusy]=useState(false),[message,setMessage]=useState(""),[error,setError]=useState(false),[listed,setListed]=useState(false);
 async function act(kind:"list"|"save"|"load"|"delete"){
  setBusy(true);setMessage("");setError(false);
  try{
   const client=createClient();const {data:{user},error:authError}=await client.auth.getUser();
   if(authError||!user||user.is_anonymous)throw Error("Sign in to a regular account to use cloud templates.");
   const list=async()=>{const {data,error}=await client.from("chart_templates").select("slot,name,source_key,updated_at").eq("user_id",user.id).order("slot");if(error)throw Error("Cloud templates unavailable. Confirm chart-template migration has been applied.");setSlots((data??[]) as Slot[]);setListed(true);return (data??[]) as Slot[]};
   if(kind==="list"){await list();setMessage("Account template slots loaded.");return}
   if(kind==="save"){
    const payload=validatedTemplate(value);if(!payload||!name.trim())throw Error("Invalid or oversized template.");
    const existing=(await list()).find(row=>row.slot===slot);
    if(existing&&!window.confirm("Replace account template in slot "+slot+"?"))return;
    const {error}=await client.from("chart_templates").upsert({user_id:user.id,slot,name:name.trim().slice(0,80),source_key:sourceKey,payload,updated_at:new Date().toISOString()},{onConflict:"user_id,slot"});
    if(error)throw Error("Cloud template could not be saved.");await list();setMessage("Template saved to your account.");return;
   }
   if(kind==="load"){
    const {data,error}=await client.from("chart_templates").select("source_key,payload").eq("user_id",user.id).eq("slot",slot).maybeSingle();
    if(error||!data)throw Error("Template slot unavailable.");
    if(data.source_key!==sourceKey)throw Error("Template belongs to a different instrument, provider or timeframe.");
    const payload=validatedTemplate(data.payload);if(!payload)throw Error("Template is invalid or uses an unsupported version.");
    if(!window.confirm("Replace the current chart settings and drawings with this template?"))return;
    onRestore(payload);setMessage("Template restored.");return;
   }
   if(!window.confirm("Delete account template slot "+slot+"?"))return;
   const {error}=await client.from("chart_templates").delete().eq("user_id",user.id).eq("slot",slot);
   if(error)throw Error("Cloud template could not be deleted.");await list();setMessage("Template removed.");
  }catch(e){setError(true);setMessage(e instanceof Error?e.message:"Cloud template unavailable.")}
  finally{setBusy(false)}
 }
 return <details className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-xs font-medium">Account chart templates</summary><div className="mt-3 space-y-2"><p className="text-xs text-muted">Explicit save and restore to your signed-in account. Up to 24 slots; source and timeframe must match. No broker credentials or quotes are uploaded. Local drawings remain independent until you choose to save or restore.</p>
 <div className="flex flex-wrap items-center gap-2"><button className="rounded border border-border px-2 py-1 text-xs" disabled={busy} onClick={()=>void act("list")}>Load account slots</button><select aria-label="Account template slot" className="rounded border border-border bg-panel p-1.5 text-xs" value={slot} onChange={e=>setSlot(Number(e.target.value))}>{Array.from({length:24},(_,i)=>i+1).map(n=><option key={n} value={n}>{n} · {slots.find(x=>x.slot===n)?.name??(listed?"Empty":"Slot")}</option>)}</select><input aria-label="Template name" className="rounded border border-border bg-panel p-1.5 text-xs" maxLength={80} value={name} onChange={e=>setName(e.target.value)}/>{(["save","load","delete"] as const).map(kind=><button key={kind} className="rounded border border-border px-2 py-1 text-xs capitalize" disabled={busy} onClick={()=>void act(kind)}>{kind}</button>)}</div>
 {message&&<p role={error?"alert":"status"} className={"text-xs "+(error?"text-negative":"text-muted")}>{message}</p>}</div></details>
}
