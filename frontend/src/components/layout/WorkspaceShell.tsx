"use client";
import type {ReactNode} from "react";
import type {LucideIcon} from "lucide-react";
import {usePathname} from "next/navigation";
import Link from "next/link";
import {Activity,CandlestickChart,BrainCircuit,ShieldCheck,ArrowLeft} from "lucide-react";
import {Sidebar} from "./Sidebar";
import {WorkspaceTabs} from "./WorkspaceTabs";
import {NavProvider} from "./NavContext";
const FEATURES: [LucideIcon,string,string][]=[[CandlestickChart,"Price-first analysis","Gold and Nasdaq research with source-specific data."],[BrainCircuit,"Evidence-driven learning","Training and forward evaluation, kept separate."],[ShieldCheck,"Research controls","Account-based access to restricted modules."]];
const AUTH=new Set(["/login","/signup","/forgot-password","/reset-password","/auth/recovery"]);
export function WorkspaceShell({children,topbar}:{children:ReactNode;topbar:ReactNode}){
 const path=(usePathname()??"").replace(/\/+$/,"");
 if(AUTH.has(path))return <div className="min-h-dvh bg-bg text-ink"><header className="flex items-center justify-between gap-2 border-b border-border px-5 py-4 sm:px-8"><Link href="/" className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-xl bg-gold/10 text-gold"><Activity size={22}/></span><span><strong className="block text-sm tracking-tight">Macro Intelligence AI</strong><span className="block text-[10px] uppercase tracking-widest text-muted">Market research platform</span></span></Link><Link href="/" className="flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft size={14}/>Terminal</Link></header>
 <main id="main-content" className="mx-auto grid min-h-[calc(100dvh-74px)] max-w-6xl items-center gap-8 p-5 sm:p-10 lg:grid-cols-2">
 <aside className="hidden space-y-8 lg:block"><div className="terminal-kicker text-gold">Institutional research workspace</div><h1 className="max-w-lg text-5xl font-semibold leading-[1.13] tracking-tight">Markets.<br/>Structure.<br/><span className="text-gold">Evidence.</span></h1><p className="max-w-md text-sm leading-7 text-muted">A single workspace for price action, macroeconomic context, simulated trading and independently evaluated learning models.</p><div className="space-y-3">{FEATURES.map(([Symbol,title,copy])=>{return <div key={title} className="flex gap-3 rounded-xl border border-border bg-panel/60 p-4"><Symbol size={20} className="shrink-0 text-gold"/><div><p className="text-sm font-medium">{title}</p><p className="mt-1 text-xs text-muted">{copy}</p></div></div>})}</div></aside>
 <div className="flex justify-center">{children}</div></main></div>;
 return <NavProvider><a href="#main-content" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[90] focus:rounded focus:bg-panel focus:p-3">Skip to content</a><div className="flex min-h-dvh bg-bg text-ink"><Sidebar/><div className="flex min-w-0 flex-1 flex-col"><div className="sticky top-0 z-30 bg-panel">{topbar}<WorkspaceTabs/></div><main id="main-content" className="workspace-content min-w-0 flex-1 p-3 sm:p-5 xl:p-6">{children}</main><footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 text-[11px] text-muted sm:px-6"><span>MACRO / Intelligence AI</span><span>Research & simulation only · No investment advice</span></footer></div></div></NavProvider>;
}
