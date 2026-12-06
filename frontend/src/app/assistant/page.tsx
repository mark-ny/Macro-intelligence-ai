"use client";
import {useEffect,useRef,useState} from "react";
import {Search,Plus,Download,Maximize2,Minimize2,Send,Save,Trash2,BookOpen,ImagePlus} from "lucide-react";
import {useChat,type ChatMessage} from "@/lib/useChat";
import {createClient} from "@/lib/supabase/client";
import {AnalystReply} from "@/components/chat/AnalystReply";
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const prompts=["Prepare a native Gold multi-timeframe research brief with counter-evidence.","Review NAS100 forward validation and learning.","Explain why a setup should be rejected.","Teach me one ICT concept with an example.","Review the virtual portfolio and risk."];
type Slot={slot:number;title:string;updated_at:string};
type Desk={source:string;checked_at:string;alignment:string;frames:Record<string,{state:string;close?:number;direction?:string;as_of?:string;window_high?:number;window_low?:number}>;objections:string[];validation:{state?:string;outcomes?:number;wilson_lower?:number;global_gate?:boolean}};
function validMessages(raw:unknown):ChatMessage[]{return Array.isArray(raw)?raw.filter((m):m is ChatMessage=>m&&["user","assistant"].includes(m.role)&&typeof m.content==="string").slice(-40).map(m=>({role:m.role,content:m.content.slice(0,4000)})):[]}
export default function AssistantPage(){
 const {messages,loading,error,sendMessage,clearConversation,replaceConversation}=useChat();
 const [input,setInput]=useState(""),[mode,setMode]=useState<"quick"|"research">("research"),[expanded,setExpanded]=useState(false),[slots,setSlots]=useState<Slot[]>([]),[slot,setSlot]=useState(1),[title,setTitle]=useState("New research"),[query,setQuery]=useState(""),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[desk,setDesk]=useState<Desk|null>(null),[deskBusy,setDeskBusy]=useState(false);
 const [quota,setQuota]=useState<string|null>(null);
 const [vision,setVision]=useState<string|null>(null),[visionBusy,setVisionBusy]=useState(false);
 const fileInput=useRef<HTMLInputElement>(null),scroll=useRef<HTMLDivElement>(null),generation=useRef(0);
 useEffect(()=>{scroll.current?.scrollTo({top:scroll.current.scrollHeight,behavior:"smooth"})},[messages,loading]);
 useEffect(()=>{const client=createClient();const {data:{subscription}}=client.auth.onAuthStateChange(event=>{if(event==="SIGNED_OUT"||event==="SIGNED_IN"){generation.current++;window.setTimeout(()=>{setSlots([]);setDesk(null);setVision(null);setQuota(null);setNotice("");setTitle("New research");setBusy(false)},0)}});return()=>subscription.unsubscribe()},[]);
 async function library(action:"list"|"load"|"save"|"delete",which=slot){
  if(busy||loading)return;const seq=++generation.current;setBusy(true);setNotice("");
  try{
   const client=createClient();const {data:{user},error:authError}=await client.auth.getUser();if(authError||!user||user.is_anonymous)throw Error("Sign in to a regular account to save conversations.");
   const list=async()=>{const {data,error}=await client.from("assistant_conversations").select("slot,title,updated_at").eq("user_id",user.id).order("slot");if(error)throw Error("Conversation storage unavailable; migration or permissions need review.");if(seq===generation.current)setSlots((data??[]) as Slot[]);return (data??[]) as Slot[]};
   if(action==="list"){await list();return}
   if(action==="save"){
    const payload=validMessages(messages);if(!payload.length||!title.trim())throw Error("Enter a title and at least one message.");
    while(payload.length>1&&new TextEncoder().encode(JSON.stringify(payload)).length>90000)payload.shift();
    if((await list()).some(s=>s.slot===which)&&!window.confirm("Replace saved conversation in slot "+which+"?"))return;
    const {error}=await client.from("assistant_conversations").upsert({user_id:user.id,slot:which,title:title.trim().slice(0,100),messages:payload,updated_at:new Date().toISOString()},{onConflict:"user_id,slot"});
    if(error)throw Error("Save failed.");await list();if(seq===generation.current)setNotice("Saved to your account.");return;
   }
   if(action==="load"){
    const {data,error}=await client.from("assistant_conversations").select("title,messages").eq("user_id",user.id).eq("slot",which).maybeSingle();if(error||!data)throw Error("Conversation not found.");
    if(seq!==generation.current)return;if(messages.length&&!window.confirm("Replace the current unsaved conversation?"))return;
    setSlot(which);setTitle(data.title);replaceConversation(validMessages(data.messages));return;
   }
   if(!window.confirm("Delete saved conversation "+which+"?"))return;
   const {error}=await client.from("assistant_conversations").delete().eq("user_id",user.id).eq("slot",which);if(error)throw Error("Delete failed.");await list();
  }catch(e){if(seq===generation.current)setNotice(e instanceof Error?e.message:"Conversation unavailable.")}
  finally{if(seq===generation.current)setBusy(false)}
 }
 async function research(asset:"XAUUSD"|"NAS100"){
  const seq=generation.current;setDeskBusy(true);setNotice("");
  try{const {data:{session}}=await createClient().auth.getSession();if(!session)throw Error("Administrator session required.");
   const res=await fetch(BASE+"/api/chat/admin/research/"+asset,{headers:{Authorization:"Bearer "+session.access_token},cache:"no-store"});if(!res.ok)throw Error("Native research unavailable ("+res.status+").");const result=await res.json();if(seq===generation.current)setDesk(result as Desk);
  }catch(e){if(seq===generation.current)setNotice(e instanceof Error?e.message:"Research unavailable.")}finally{setDeskBusy(false)}
 }
 async function quotaStatus(){
  const seq=generation.current;
  try{const {data:{session}}=await createClient().auth.getSession();if(!session)throw Error("Administrator session required.");
   const res=await fetch(BASE+"/api/chat/admin/quota",{headers:{Authorization:"Bearer "+session.access_token},cache:"no-store"});if(!res.ok)throw Error("Quota report unavailable.");
   const v=await res.json();if(seq===generation.current)setQuota(v.reserved_last_24h+"/"+v.limit_24h+" requests per 24h · "+v.reserved_last_minute+"/"+v.limit_minute+" per minute (internal reservations, not provider quota)");
  }catch(e){if(seq===generation.current)setNotice(e instanceof Error?e.message:"Quota report unavailable.")}
 }
 async function screenshot(file:File){
  if(visionBusy)return;
  if(!["image/png","image/jpeg"].includes(file.type)||file.size>1000000){setNotice("Choose a PNG/JPEG screenshot under 1 MB.");return}
  if(!window.confirm("Send this screenshot to the configured OpenRouter vision model for analysis? Remove account numbers, balances or other sensitive information first. The image is not saved by Macro."))return;
  const seq=generation.current;setVisionBusy(true);setVision(null);setNotice("");
  try{const {data:{session}}=await createClient().auth.getSession();if(!session)throw Error("Administrator session required.");
   const image=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=reject;reader.readAsDataURL(file)});
   const response=await fetch(BASE+"/api/chat/admin/chart-image",{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+session.access_token},body:JSON.stringify({question:(input.trim()||"Explain the visible chart structure, annotations and limitations.").slice(0,1000),mime:file.type,image})});
   if(!response.ok)throw Error("Screenshot analysis unavailable ("+response.status+").");
   const result=await response.json();if(seq===generation.current)setVision(String(result.reply));
  }catch(e){if(seq===generation.current)setNotice(e instanceof Error?e.message:"Screenshot analysis unavailable.")}
  finally{setVisionBusy(false)}
 }
 function submit(text:string){if(loading||!text.trim())return;setInput("");void sendMessage(text,mode)}
 function exportReport(){const blob=new Blob([title+"\nResearch only · "+new Date().toISOString()+"\n\n"+messages.map(m=>m.role.toUpperCase()+"\n"+m.content).join("\n\n")],{type:"text/plain"});const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download="macro-research.txt";a.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000)}
 const button="flex items-center justify-center gap-1.5 rounded-md border border-border px-2.5 py-2 text-xs hover:border-gold disabled:opacity-40";
 return <div className={(expanded?"fixed inset-0 z-[80] bg-bg p-3 sm:p-5 ":"")+"flex min-h-[70vh] flex-col gap-3"} style={{height:expanded?"100dvh":"calc(100dvh - 150px)"}}>
 <header className="flex flex-wrap items-center justify-between gap-2"><div><p className="text-[10px] uppercase tracking-[.17em] text-muted">Institutional research desk</p><h1 className="text-xl font-semibold tracking-tight">Macro AI Assistant</h1></div><div className="flex gap-2"><select className={button+" bg-panel"} aria-label="Response mode" value={mode} onChange={e=>setMode(e.target.value as typeof mode)}><option value="research">Research mode</option><option value="quick">Quick answer</option></select><button className={button} onClick={()=>setExpanded(v=>!v)} aria-label="Toggle full screen">{expanded?<Minimize2 size={15}/>:<Maximize2 size={15}/>}</button></div></header>
 <div className="flex min-h-0 flex-1 flex-col gap-3 lg:flex-row">
 <aside className="shrink-0 space-y-2 overflow-y-auto rounded-xl border border-border bg-panel p-3 lg:w-64"><div className="flex justify-between"><h2 className="text-xs font-semibold">Conversations</h2><button className={button} disabled={loading||busy} onClick={()=>{if(!messages.length||window.confirm("Start a new conversation? Unsaved messages will be cleared.")){clearConversation();setTitle("New research")}}}><Plus size={13}/> New</button></div><button className={button+" w-full"} disabled={busy||loading} onClick={()=>void library("list")}><BookOpen size={14}/> Load account library</button><div className="flex items-center gap-2 rounded border border-border p-2"><Search size={13}/><input aria-label="Search saved titles" className="min-w-0 flex-1 bg-transparent text-xs" placeholder="Search titles" value={query} onChange={e=>setQuery(e.target.value)}/></div><div className="max-h-40 space-y-1 overflow-y-auto lg:max-h-[32vh]">{slots.filter(s=>s.title.toLowerCase().includes(query.toLowerCase())).map(s=><div key={s.slot} className="flex items-center gap-1"><button className={button+" min-w-0 flex-1 !justify-start truncate"} disabled={busy||loading} onClick={()=>void library("load",s.slot)}>{s.slot} · {s.title}</button><button className={button} disabled={busy||loading} aria-label={"Delete "+s.title} onClick={()=>void library("delete",s.slot)}><Trash2 size={13}/></button></div>)}</div><label className="block text-xs text-muted">Title<input className="mt-1 w-full rounded border border-border bg-bg p-2 text-ink" maxLength={100} value={title} onChange={e=>setTitle(e.target.value)}/></label><select aria-label="Save slot" className={button+" w-full bg-bg"} value={slot} onChange={e=>setSlot(Number(e.target.value))}>{Array.from({length:24},(_,i)=><option key={i+1} value={i+1}>{i+1} · {slots.find(s=>s.slot===i+1)?.title??"Slot"}</option>)}</select><div className="flex gap-2"><button className={button+" flex-1"} disabled={busy||loading||!messages.length} onClick={()=>void library("save")}><Save size={13}/> Save / rename</button><button className={button} disabled={!messages.length} onClick={exportReport} title="Export conversation"><Download size={14}/></button></div><button className={button+" w-full"} onClick={()=>void quotaStatus()}>Check AI usage</button>{quota&&<p className="text-[10px] text-muted">{quota}</p>}<p className="text-[10px] text-muted">Explicit account save. Telegram history remains separate. No automatic cross-account sharing.</p></aside>
 <main className="flex min-h-0 min-w-0 flex-1 flex-col rounded-xl border border-border bg-panel"><div className="flex flex-wrap items-center gap-2 border-b border-border p-3"><span className="mr-auto text-xs font-medium">{title}</span><button className={button} disabled={deskBusy} onClick={()=>void research("XAUUSD")}>Gold evidence</button><button className={button} disabled={deskBusy} onClick={()=>void research("NAS100")}>NAS100 evidence</button></div>
 <div ref={scroll} className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 sm:p-5">
 {notice&&<p role="status" className="rounded border border-border p-2 text-xs text-muted">{notice}</p>}
 {desk&&<section className="space-y-2 rounded-lg border border-border bg-bg p-3 text-xs"><div className="flex justify-between"><strong>{desk.source}</strong><button onClick={()=>setDesk(null)}>Close</button></div><p className="text-muted">{desk.checked_at} · Alignment: {desk.alignment}</p><div className="grid gap-2 sm:grid-cols-3">{Object.entries(desk.frames).map(([frame,v])=><div key={frame} className="rounded border border-border p-2"><strong>{frame}</strong><p>{v.state} · {v.direction??"—"}</p><p>Close {v.close??"—"}</p><p className="text-muted">{v.as_of??"No observation"}</p>{v.window_high!==undefined&&v.window_low!==undefined&&<svg viewBox="0 0 160 30" className="mt-2 w-full" role="img" aria-label="Prior range and latest close"><line x1="8" x2="152" y1="15" y2="15" stroke="currentColor" opacity=".4"/><circle cx={Math.max(8,Math.min(152,8+144*((v.close??v.window_low)-v.window_low)/Math.max(.000001,v.window_high-v.window_low)))} cy="15" r="4" fill="#60a5fa"/></svg>}</div>)}</div><p>Validation: {desk.validation.state??"unavailable"} · {desk.validation.outcomes??"—"} outcomes · {desk.validation.global_gate?"global gate passed":"gate not passed"}</p>{desk.objections.map(o=><p key={o} className="text-muted">• {o}</p>)}<p className="text-muted">Research only. Range markers are not price forecasts.</p></section>}
 {vision&&<section className="rounded border border-border bg-bg p-3 text-sm"><div className="mb-2 flex justify-between text-xs"><strong>Screenshot analysis · not live market evidence</strong><button onClick={()=>setVision(null)}>Close</button></div><AnalystReply text={vision}/></section>}
 {!messages.length&&<div className="space-y-3"><h2 className="text-lg font-medium">What would you like to research?</h2><div className="grid gap-2 sm:grid-cols-2">{prompts.map(p=><button className={button+" !justify-start text-left"} key={p} onClick={()=>submit(p)}>{p}</button>)}</div></div>}
 {messages.map((m,i)=><div key={i} className={"flex "+(m.role==="user"?"justify-end":"justify-start")}><div className={"max-w-[95%] rounded-lg px-3 py-2 text-sm sm:max-w-[85%] "+(m.role==="user"?"bg-gold/10":"bg-bg")}>{m.role==="assistant"?<AnalystReply text={m.content}/>:<span className="whitespace-pre-wrap break-words">{m.content}</span>}</div></div>)}
 {loading&&<p role="status" className="text-xs text-muted">Researching within the available AI quota…</p>}{error&&<p role="alert" className="text-xs text-negative">{error}</p>}
 </div><form className="flex gap-2 border-t border-border p-3" onSubmit={e=>{e.preventDefault();submit(input)}}><input ref={fileInput} type="file" accept="image/png,image/jpeg" className="hidden" onChange={e=>{const file=e.target.files?.[0];e.target.value="";if(file)void screenshot(file)}}/><button type="button" className={button+" self-start"} disabled={visionBusy||loading} title="Analyze a chart screenshot (admin)" aria-label="Analyze chart screenshot" onClick={()=>fileInput.current?.click()}><ImagePlus size={17}/></button><textarea rows={2} maxLength={4000} aria-label="Research question" placeholder="Ask about market structure, risk or learning evidence…" value={input} onChange={e=>setInput(e.target.value)} className="min-w-0 flex-1 resize-none rounded-lg border border-border bg-bg p-3 text-sm" disabled={loading}/><button type="submit" className="rounded-lg bg-gold px-3 text-bg disabled:opacity-40" aria-label="Send" disabled={loading||!input.trim()}><Send size={17}/></button></form><p className="px-3 pb-2 text-[10px] text-muted">Research and simulated outcomes only. Quick mode limits tool rounds; actual AI quota is shared. Responses are not streamed.</p></main>
 </div></div>
}
