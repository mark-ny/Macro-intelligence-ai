"use client";
import {BarChart3,Bell,BrainCircuit,CandlestickChart,Landmark,LayoutDashboard,Menu,Settings,Telescope,X,PanelLeftClose,PanelLeftOpen,Activity,ChevronRight} from "lucide-react";
import type {LucideIcon} from "lucide-react";
import {WORKSPACES,findWorkspace} from "@/lib/workspaces";
import Link from "next/link";
import {usePathname} from "next/navigation";
import {useEffect} from "react";
import {useNav} from "@/components/layout/NavContext";
import {AccountStatus} from "@/components/layout/AccountStatus";
const ICONS:Record<string,LucideIcon>={terminal:LayoutDashboard,macro:Landmark,ict:CandlestickChart,research:Telescope,learning:BrainCircuit,strategy:BarChart3,notifications:Bell,settings:Settings};
export function Sidebar(){
 const activeWorkspace=findWorkspace(usePathname())?.workspace.id;
 const {open,setOpen,collapsed,toggleCollapsed}=useNav();
 useEffect(()=>{if(!open)return;const key=(e:KeyboardEvent)=>{if(e.key==="Escape")setOpen(false)};document.addEventListener("keydown",key);return()=>document.removeEventListener("keydown",key)},[open,setOpen]);
 return <>
 <button type="button" onClick={()=>setOpen(!open)} aria-label={open?"Close navigation menu":"Open navigation menu"} aria-expanded={open} aria-controls="workspace-navigation" className={"fixed top-3 z-[52] grid h-11 w-11 place-items-center rounded-lg border border-border bg-panel text-ink lg:hidden "+(open?"left-[196px]":"left-3")}>{open?<X size={19}/>:<Menu size={19}/>}</button>
 {open&&<button aria-label="Close navigation" tabIndex={-1} className="workspace-mobile-scrim fixed inset-0 z-[51] lg:hidden" onClick={()=>setOpen(false)}/>}
 <nav id="workspace-navigation" aria-label="Main navigation" data-collapsed={collapsed} data-open={open} className={"workspace-sidebar fixed inset-y-0 left-0 z-[51] flex w-[248px] shrink-0 flex-col border-r border-border bg-panel lg:sticky lg:top-0 lg:h-dvh lg:translate-x-0 "+(collapsed?"lg:w-[72px] ":"lg:w-[232px] ")+(open?"translate-x-0":"-translate-x-full")}>
 <div className="flex h-[72px] shrink-0 items-center justify-between gap-2 border-b border-border px-4">
 <Link href="/" className="flex min-w-0 items-center gap-3" onClick={()=>setOpen(false)}><span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-gold/10 text-gold ring-1 ring-inset ring-gold/25"><Activity size={21} strokeWidth={2}/></span><span className="nav-copy min-w-0"><span className="block text-[13px] font-bold tracking-tight leading-tight">MACRO</span><span className="block text-[10px] tracking-[.17em] text-muted uppercase">Intelligence AI</span></span></Link>
 <button className="nav-copy hidden rounded p-1.5 text-muted hover:text-ink lg:block" onClick={toggleCollapsed} aria-label="Collapse sidebar" title="Collapse sidebar"><PanelLeftClose size={17}/></button>
 </div>
 {collapsed&&<button className="mx-auto mt-3 hidden rounded-md border border-border p-2 text-muted hover:text-ink lg:block" onClick={toggleCollapsed} title="Expand sidebar" aria-label="Expand sidebar"><PanelLeftOpen size={18}/></button>}
 <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2.5 py-5">
 {["workspace","utility"].map(section=><div key={section} className={section==="utility"?"mt-5 border-t border-border pt-5":""}>
 <p className="nav-copy mb-2 px-3 text-[10px] font-semibold uppercase tracking-[.18em] text-muted">{section==="workspace"?"Workspaces":"System"}</p>
 <ul className="space-y-1">{WORKSPACES.filter(w=>w.section===section).map(w=>{const Icon=ICONS[w.id]??LayoutDashboard;const active=activeWorkspace===w.id;return <li key={w.id}><Link href={w.href} onClick={()=>setOpen(false)} aria-current={active?"location":undefined} aria-label={w.label} title={w.label} className={"nav-item group flex min-h-11 items-center gap-3 rounded-lg px-3 py-2 text-[13px] font-medium "+(active?"bg-gold/10 text-gold ring-1 ring-inset ring-gold/15":"text-muted hover:bg-ink/[.045] hover:text-ink")}><Icon size={18} className="shrink-0" aria-hidden="true"/><span className="nav-copy flex-1">{w.label}</span>{active&&<ChevronRight size={13} className="nav-copy shrink-0"/>}</Link></li>})}</ul></div>)}
 </div>
 <div className="nav-copy mx-3 mb-3 hidden rounded-lg lg:block border border-border bg-bg/50 p-3"><p className="text-[10px] uppercase tracking-widest text-muted">Research workspace</p><p className="mt-1 text-xs font-medium">Price-first intelligence</p><p className="mt-1 text-[10px] text-muted">Simulation · no live execution</p></div>
 <AccountStatus/>
 </nav>
 </>;
}
