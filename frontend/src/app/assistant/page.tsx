"use client";
import {useEffect,useRef,useState} from "react";
import {Search,Plus,Download,Maximize2,Minimize2,Send,Save,Trash2,BookOpen,ImagePlus} from "lucide-react";
import {useChat,type ChatMessage} from "@/lib/useChat";
import {createClient} from "@/lib/supabase/client";
import {AnalystReply} from "@/components/chat/AnalystReply";
import {useChatViewport} from "@/components/chat/useChatViewport";
import VoiceConversation from "@/components/chat/VoiceConversation";
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const prompts=["Prepare a native Gold multi-timeframe research brief with counter-evidence.","Review NAS100 forward validation and learning.","Explain why a setup should be rejected.","Teach me one ICT concept with an example.","Review the virtual portfolio and risk."];
type Slot={slot:number;title:string;updated_at:string};
type Desk={source:string;checked_at:string;alignment:string;frames:Record<string,{state:string;close?:number;direction?:string;as_of?:string;window_high?:number;window_low?:number}>;objections:string[];validation:{state?:string;outcomes?:number;wilson_lower?:number;global_gate?:boolean}};
function validMessages(raw:unknown):ChatMessage[]{return Array.isArray(raw)?raw.filter((m):m is ChatMessage=>m&&["user","assistant"].includes(m.role)&&typeof m.content==="string").slice(-40).map(m=>({role:m.role,content:m.content.slice(0,4000)})):[]}
export default function AssistantPage(){
 const {messages,loading,error,draft,sendMessage,clearConversation,replaceConversation,getVoiceReply}=useChat();
 const [input,setInput]=useState(""),[mode,setMode]=useState<"quick"|"research">("research"),[expanded,setExpanded]=useState(false),[slots,setSlots]=useState<Slot[]>([]),[slot,setSlot]=useState(1),[title,setTitle]=useState("New research"),[query,setQuery]=useState(""),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[desk,setDesk]=useState<Desk|null>(null),[deskBusy,setDeskBusy]=useState(false);
 const viewport=useChatViewport<HTMLDivElement>(expanded);
 const [voiceOpen,setVoiceOpen]=useState(false);
 const [voiceActive,setVoiceActive]=useState(false),[libraryOpen,setLibraryOpen]=useState(false);
 const [stream,setStream]=useState(true),[pairCode,setPairCode]=useState(""),[linkRevision,setLinkRevision]=useState<number|null>(null),[linked,setLinked]=useState(false),[linkBusy,setLinkBusy]=useState(false);
 const [quota,setQuota]=useState<string|null>(null);
 const [vision,setVision]=useState<string|null>(null),[visionBusy,setVisionBusy]=useState(false);
 const fileInput=useRef<HTMLInputElement>(null),scroll=useRef<HTMLDivElement>(null),generation=useRef(0);
 useEffect(()=>{scroll.current?.scrollTo({top:scroll.current.scrollHeight,behavior:"smooth"})},[messages,loading,draft]);
 useEffect(()=>{const client=createClient();const {data:{subscription}}=client.auth.onAuthStateChange(event=>{if(event==="SIGNED_OUT"||event==="SIGNED_IN"){generation.current++;window.setTimeout(()=>{setSlots([]);setDesk(null);setVision(null);setQuota(null);setPairCode("");setLinkRevision(null);setLinked(false);setLinkBusy(false);setNotice("");setTitle("New research");setBusy(false)},0)}});return()=>subscription.unsubscribe()},[]);
 async function library(action:"list"|"load"|"save"|"delete",which=slot){
  if(busy||loading||voiceActive)return;const seq=++generation.current;setBusy(true);setNotice("");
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
 async function link(action:"issue"|"load"|"save"|"unlink"){
  if(linkBusy||loading||voiceActive)return;const seq=generation.current;setLinkBusy(true);setNotice("");
  try{
   const {data:{session}}=await createClient().auth.getSession();if(!session)throw Error("Administrator session required.");
   const base=BASE+"/api/chat/admin/telegram-link",headers={"Authorization":"Bearer "+session.access_token,"Content-Type":"application/json"};
   if(action==="unlink"&&!window.confirm("Unlink this Telegram conversation and erase its shared history?"))return;
   if(action==="save"&&!window.confirm("Replace the shared Telegram history with the current conversation (latest 12 messages)?"))return;
   const response=await fetch(base+(action==="save"?"/history":""),{method:action==="issue"?"POST":action==="save"?"PUT":action==="unlink"?"DELETE":"GET",headers,cache:"no-store",...(action==="save"?{body:JSON.stringify({revision:linkRevision,messages:messages.slice(-12).map(m=>({role:m.role,content:m.content.slice(0,2000)}))})}:{})});
   if(!response.ok)throw Error(response.status===409?"Link unavailable or shared thread changed. Reload it first.":"Link operation failed ("+response.status+").");
   const data=await response.json();if(seq!==generation.current)return;
   if(action==="issue"){setPairCode("/link "+data.code);setNotice("Send this command only to your private Macro Telegram bot within five minutes. Pairing clears its previous memory.");return}
   if(action==="unlink"){setLinked(false);setPairCode("");setLinkRevision(null);setNotice("Shared Telegram history cleared and unlinked.");return}
   if(action==="save"){setLinkRevision(null);setNotice("Shared history saved. Reload the thread before the next save.");return}
   setLinked(data.linked===true);setPairCode("");setLinkRevision(data.linked&&data.memory?data.revision:null);
   if(data.linked&&data.memory){if(!messages.length||window.confirm("Load shared Telegram history into the current conversation?"))replaceConversation(validMessages(data.messages));else setLinkRevision(null)}
   else setNotice(data.linked?"Linked, but memory is disabled in Telegram.":"No linked account. Create a pairing code.");
  }catch(e){if(seq===generation.current)setNotice(e instanceof Error?e.message:"Telegram link unavailable.")}
  finally{if(seq===generation.current)setLinkBusy(false)}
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
 function submit(text:string){if(loading||voiceActive||!text.trim())return;setInput("");void sendMessage(text,mode,stream)}
 function exportReport(){const blob=new Blob([title+"\nResearch only · "+new Date().toISOString()+"\n\n"+messages.map(m=>m.role.toUpperCase()+"\n"+m.content).join("\n\n")],{type:"text/plain"});const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download="macro-research.txt";a.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000)}
 const button="flex min-w-0 items-center justify-center gap-1.5 rounded-md border border-border px-2.5 py-2 text-xs hover:border-gold disabled:opacity-40";
 return <div ref={viewport} onKeyDown={e=>{if(expanded&&e.key==="Escape"&&!e.nativeEvent.isComposing)setExpanded(false)}} className={"assistant-page flex w-full min-w-0 flex-col gap-3 "+(expanded?"assistant-expanded fixed inset-x-0 z-[80] overflow-y-auto overscroll-contain bg-bg p-3 sm:p-5 xl:overflow-hidden":"xl:h-[calc(100dvh-150px)] xl:min-h-[42rem]")}>
 <header className="flex shrink-0 flex-wrap items-center justify-between gap-2"><div><p className="text-[10px] uppercase tracking-[.17em] text-muted">Institutional research desk</p><h1 className="text-xl font-semibold tracking-tight">Macro AI Assistant</h1></div><div className="flex flex-wrap items-center gap-2"><button type="button" className={button+" xl:hidden"} aria-expanded={libraryOpen} aria-controls="assistant-library" onClick={()=>setLibraryOpen(v=>!v)}><BookOpen size={14}/>{libraryOpen?"Hide conversations":"Conversations"}</button><select className={button+" bg-panel"} aria-label="Response mode" value={mode} disabled={voiceActive} onChange={e=>setMode(e.target.value as typeof mode)}><option value="research">Research mode</option><option value="quick">Quick answer</option></select><button className={button} onClick={()=>setExpanded(v=>!v)} aria-label="Toggle full screen" aria-pressed={expanded}>{expanded?<Minimize2 size={15}/>:<Maximize2 size={15}/>}</button></div></header>
 <div className="flex min-w-0 flex-col gap-3 xl:min-h-0 xl:flex-1 xl:flex-row">
 <aside id="assistant-library" className={(libraryOpen?"block ":"hidden ")+"w-full min-w-0 shrink-0 space-y-2 rounded-xl border border-border bg-panel p-3 xl:block xl:w-64 xl:overflow-y-auto"}><div className="flex justify-between"><h2 className="text-xs font-semibold">Conversations</h2><button className={button} disabled={loading||busy||voiceActive} onClick={()=>{if(!messages.length||window.confirm("Start a new conversation? Unsaved messages will be cleared.")){clearConversation();setTitle("New research")}}}><Plus size={13}/> New</button></div><button className={button+" w-full"} disabled={busy||loading||voiceActive} onClick={()=>void library("list")}><BookOpen size={14}/> Load account library</button><div className="flex items-center gap-2 rounded border border-border p-2"><Search size={13}/><input aria-label="Search saved titles" className="min-w-0 flex-1 bg-transparent text-xs" placeholder="Search titles" value={query} onChange={e=>setQuery(e.target.value)}/></div><div className="max-h-40 space-y-1 overflow-y-auto xl:max-h-[32vh]">{slots.filter(s=>s.title.toLowerCase().includes(query.toLowerCase())).map(s=><div key={s.slot} className="flex items-center gap-1"><button className={button+" min-w-0 flex-1 !justify-start truncate"} disabled={busy||loading||voiceActive} onClick={()=>void library("load",s.slot)}>{s.slot} · {s.title}</button><button className={button} disabled={busy||loading||voiceActive} aria-label={"Delete "+s.title} onClick={()=>void library("delete",s.slot)}><Trash2 size={13}/></button></div>)}</div><label className="block text-xs text-muted">Title<input className="mt-1 w-full rounded border border-border bg-bg p-2 text-ink" maxLength={100} value={title} onChange={e=>setTitle(e.target.value)}/></label><select aria-label="Save slot" className={button+" w-full bg-bg"} value={slot} onChange={e=>setSlot(Number(e.target.value))}>{Array.from({length:24},(_,i)=><option key={i+1} value={i+1}>{i+1} · {slots.find(s=>s.slot===i+1)?.title??"Slot"}</option>)}</select><div className="flex gap-2"><button className={button+" flex-1"} disabled={busy||loading||voiceActive||!messages.length} onClick={()=>void library("save")}><Save size={13}/> Save / rename</button><button className={button} disabled={!messages.length} onClick={exportReport} title="Export conversation"><Download size={14}/></button></div><details className="rounded border border-border p-2 text-xs"><summary className="cursor-pointer font-medium">Telegram shared thread</summary><div className="mt-2 space-y-2"><p className="text-muted">Admin-only, explicit sync. Only the configured private bot can redeem a single-use code.</p><button className={button+" w-full"} disabled={linkBusy||loading||voiceActive} onClick={()=>void link("issue")}>Create pairing code</button>{pairCode&&<p className="select-all break-all rounded bg-bg p-2 font-mono">{pairCode}</p>}<button className={button+" w-full"} disabled={linkBusy||loading} onClick={()=>void link("load")}>Load shared history</button><button className={button+" w-full"} disabled={linkBusy||loading||linkRevision===null} onClick={()=>void link("save")}>Save shared history</button><button className={button+" w-full"} disabled={linkBusy||loading||!linked} onClick={()=>void link("unlink")}>Unlink and clear</button></div></details><button className={button+" w-full"} onClick={()=>void quotaStatus()}>Check AI usage</button>{quota&&<p className="text-[10px] text-muted">{quota}</p>}<p className="text-[10px] text-muted">Explicit account save. Saved conversations remain separate from the explicitly linked shared Telegram thread.</p></aside>
 <section aria-label="Assistant conversation" className="flex w-full min-w-0 flex-col rounded-xl border border-border bg-panel xl:min-h-0 xl:w-auto xl:flex-1"><div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border p-3"><span className="mr-auto min-w-0 max-w-full break-words text-xs font-medium">{title}</span><button className={button} disabled={deskBusy} onClick={()=>void research("XAUUSD")}>Gold evidence</button><button className={button} disabled={deskBusy} onClick={()=>void research("NAS100")}>NAS100 evidence</button></div>
 <div ref={scroll} className="min-h-[12rem] max-h-[55dvh] space-y-3 overflow-y-auto overflow-x-hidden break-words p-3 [overflow-wrap:anywhere] sm:p-5 xl:min-h-0 xl:max-h-none xl:flex-1">
 {notice&&<p role="status" className="rounded border border-border p-2 text-xs text-muted">{notice}</p>}
 {desk&&<section className="space-y-2 rounded-lg border border-border bg-bg p-3 text-xs"><div className="flex justify-between"><strong>{desk.source}</strong><button onClick={()=>setDesk(null)}>Close</button></div><p className="text-muted">{desk.checked_at} · Alignment: {desk.alignment}</p><div className="grid min-w-0 gap-2 sm:grid-cols-2 2xl:grid-cols-3">{Object.entries(desk.frames).map(([frame,v])=><div key={frame} className="rounded border border-border p-2"><strong>{frame}</strong><p>{v.state} · {v.direction??"—"}</p><p>Close {v.close??"—"}</p><p className="text-muted">{v.as_of??"No observation"}</p>{v.window_high!==undefined&&v.window_low!==undefined&&<svg viewBox="0 0 160 30" className="mt-2 w-full" role="img" aria-label="Prior range and latest close"><line x1="8" x2="152" y1="15" y2="15" stroke="currentColor" opacity=".4"/><circle cx={Math.max(8,Math.min(152,8+144*((v.close??v.window_low)-v.window_low)/Math.max(.000001,v.window_high-v.window_low)))} cy="15" r="4" fill="#60a5fa"/></svg>}</div>)}</div><p>Validation: {desk.validation.state??"unavailable"} · {desk.validation.outcomes??"—"} outcomes · {desk.validation.global_gate?"global gate passed":"gate not passed"}</p>{desk.objections.map(o=><p key={o} className="text-muted">• {o}</p>)}<p className="text-muted">Research only. Range markers are not price forecasts.</p></section>}
 {vision&&<section className="rounded border border-border bg-bg p-3 text-sm"><div className="mb-2 flex justify-between text-xs"><strong>Screenshot analysis · not live market evidence</strong><button onClick={()=>setVision(null)}>Close</button></div><AnalystReply text={vision}/></section>}
 {!messages.length&&<div className="space-y-3"><h2 className="text-lg font-medium">What would you like to research?</h2><div className="grid gap-2 sm:grid-cols-2">{prompts.map(p=><button className={button+" !justify-start text-left"} key={p} onClick={()=>submit(p)}>{p}</button>)}</div></div>}
 {messages.map((m,i)=><div key={i} className={"flex "+(m.role==="user"?"justify-end":"justify-start")}><div className={"min-w-0 max-w-full rounded-lg px-3 py-2 text-sm sm:max-w-[85%] "+(m.role==="user"?"bg-gold/10":"bg-bg")}>{m.role==="assistant"?<AnalystReply text={m.content}/>:<span className="whitespace-pre-wrap break-words">{m.content}</span>}</div></div>)}
 {loading&&draft&&<div className="rounded bg-bg p-3 text-sm"><p className="mb-1 text-[10px] text-muted">Streaming draft · not final evidence</p><AnalystReply text={draft}/></div>}{loading&&<p role="status" className="text-xs text-muted">Researching within the available AI quota…</p>}{error&&<p role="alert" className="text-xs text-negative">{error}</p>}
 </div>
 <button type="button" className={button+" mx-2 shrink-0 md:hidden"} aria-controls="voice-conversation" aria-expanded={voiceOpen||voiceActive} disabled={voiceActive} onClick={()=>setVoiceOpen(v=>!v)}>{voiceActive?"Voice active":voiceOpen?"Hide voice controls":"Voice conversation"}</button>
 <div className={(voiceOpen||voiceActive?"block ":"hidden ")+"min-w-0 shrink-0 md:block [&_select]:max-w-full"}><VoiceConversation loading={loading||busy||linkBusy||visionBusy} lastReply={[...messages].reverse().find(m=>m.role==="assistant")?.content??""} getReply={getVoiceReply} onActive={setVoiceActive} ask={(text,signal,userId)=>sendMessage(text,mode,stream,{signal,userId})}/></div><form className="flex shrink-0 items-start gap-2 border-t border-border p-2 sm:p-3" onSubmit={e=>{e.preventDefault();submit(input)}}><input ref={fileInput} type="file" accept="image/png,image/jpeg" className="hidden" onChange={e=>{const file=e.target.files?.[0];e.target.value="";if(file)void screenshot(file)}}/><button type="button" className={button+" shrink-0 self-start"} disabled={visionBusy||loading||voiceActive} title="Analyze a chart screenshot (admin)" aria-label="Analyze chart screenshot" onClick={()=>fileInput.current?.click()}><ImagePlus size={17}/></button><textarea rows={2} maxLength={4000} aria-label="Research question" placeholder="Ask about market structure, risk or learning evidence…" value={input} onChange={e=>setInput(e.target.value)} className="min-w-0 flex-1 resize-none rounded-lg border border-border bg-bg p-2 text-base sm:p-3 md:text-sm" disabled={loading||voiceActive}/><button type="submit" className="shrink-0 self-stretch rounded-lg bg-gold px-3 text-bg disabled:opacity-40" aria-label="Send" disabled={loading||voiceActive||!input.trim()}><Send size={17}/></button></form><p className="px-3 pb-2 text-[10px] text-muted">Research and simulated outcomes only. Quick mode limits tool rounds; actual AI quota is shared. <label className="ml-2"><input type="checkbox" checked={stream} disabled={loading||voiceActive} onChange={e=>setStream(e.target.checked)}/> Stream responses</label></p></section>
 </div></div>
}
