"use client";
import {useEffect,useRef,useState} from "react";
import {Search,ArrowUpRight,LockKeyhole,X} from "lucide-react";
import {useRouter} from "next/navigation";
import {WORKSPACES} from "@/lib/workspaces";
const routes=WORKSPACES.flatMap(w=>w.tabs.map(t=>({...t,workspace:w.label})));
export function CommandPalette(){
 const dialog=useRef<HTMLDialogElement>(null),trigger=useRef<HTMLButtonElement>(null),input=useRef<HTMLInputElement>(null);
 const [query,setQuery]=useState(""),[active,setActive]=useState(0);
 const matches=routes.filter(t=>(t.label+" "+t.workspace+" "+t.href).toLowerCase().includes(query.trim().toLowerCase())).slice(0,12);
 const router=useRouter();
 function open(){setQuery("");setActive(0);if(!dialog.current?.open){dialog.current?.showModal();input.current?.focus()}}
 function close(){dialog.current?.close();trigger.current?.focus()}
 function go(href:string){close();router.push(href)}
 useEffect(()=>{const shortcut=(e:KeyboardEvent)=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();if(dialog.current?.open){dialog.current.close();trigger.current?.focus()}else{setQuery("");setActive(0);dialog.current?.showModal();input.current?.focus()}}};document.addEventListener("keydown",shortcut);return()=>document.removeEventListener("keydown",shortcut)},[]);
 return <>
 <button ref={trigger} onClick={open} className="flex h-9 items-center gap-2 rounded-lg border border-border bg-bg/70 px-3 text-xs text-muted hover:text-ink" aria-label="Search workspaces"><Search size={15}/><span className="hidden md:inline">Search workspaces</span><kbd className="ml-4 hidden rounded border border-border px-1.5 py-0.5 font-mono text-[10px] lg:inline">Ctrl K</kbd></button>
 <dialog ref={dialog} aria-label="Search workspaces" onClose={()=>trigger.current?.focus()} className="command-dialog m-auto w-[min(94vw,560px)] max-w-none rounded-2xl border border-border bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/65">
 <div className="flex items-center gap-3 border-b border-border p-4"><Search size={20} className="text-gold"/><input ref={input} aria-label="Search by page name" placeholder="Find a page, chart or research tool…" value={query} onChange={e=>{setQuery(e.target.value);setActive(0)}} onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();setActive(v=>Math.min(Math.max(0,matches.length-1),v+1))}if(e.key==="ArrowUp"){e.preventDefault();setActive(v=>Math.max(0,v-1))}if(e.key==="Enter"&&matches[active]){e.preventDefault();go(matches[active].href)}}} className="min-w-0 flex-1 bg-transparent text-sm outline-none"/><button onClick={close} aria-label="Close search" className="rounded p-1.5 text-muted"><X size={18}/></button></div>
 <div className="max-h-[55vh] overflow-y-auto p-2">{matches.length?matches.map((t,i)=><button key={t.href} onMouseEnter={()=>setActive(i)} onClick={()=>go(t.href)} className={"flex w-full items-center justify-between rounded-lg p-3 text-left "+(i===active?"bg-gold/10 text-gold":"text-ink")}><span><span className="block text-sm font-medium">{t.label}</span><span className="block text-[11px] text-muted">{t.workspace}</span></span>{t.restricted?<LockKeyhole size={14} aria-label="Administrator access required"/>:<ArrowUpRight size={15}/>}</button>):<p className="p-6 text-center text-sm text-muted">No matching workspace.</p>}</div>
 <div className="flex gap-4 border-t border-border px-4 py-3 text-[11px] text-muted"><span>↑ ↓ Navigate</span><span>Enter Open</span><span>Esc Close</span></div>
 </dialog></>
}
