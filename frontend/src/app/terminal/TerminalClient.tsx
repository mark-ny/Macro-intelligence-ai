"use client";
import {useEffect,useState,useSyncExternalStore} from "react";
import {chartLabel, latestClose, liveBid, radarReady} from "./freshness";
import {useGoldBid} from "./useGoldBid";
import Link from "next/link";
import {Activity,RefreshCw,ArrowUpRight,LineChart,Layers3,BrainCircuit,ShieldCheck} from "lucide-react";
import {useRouter} from "next/navigation";
import {PriceChart} from "../ict-workspace/PriceChart";
import type {InstitutionalTerminal,StrategyLab} from "@/lib/apiClient";

type Asset="XAUUSD"|"NQ";
type Frame="5m"|"15m"|"1h"|"4h"|"daily"|"weekly"|"monthly";
const PREF="macro-terminal-preference-v1";
const labels={XAUUSD:"Gold · XAU/USD",NQ:"Nasdaq · QQQ proxy"};
const format=(v:number|null|undefined)=>v==null?"—":v.toLocaleString(undefined,{maximumFractionDigits:3});
function subscribe(fn:()=>void){window.addEventListener("storage",fn);window.addEventListener("macro-terminal-preference",fn);return()=>{window.removeEventListener("storage",fn);window.removeEventListener("macro-terminal-preference",fn)}}
function readPrefs(){try{return localStorage.getItem(PREF)??"XAUUSD:daily:both"}catch{return "XAUUSD:daily:both"}}
function savePrefs(value:string){try{localStorage.setItem(PREF,value);window.dispatchEvent(new Event("macro-terminal-preference"))}catch{}}
function Clock({now,zone,label}:{now:number;zone:string;label:string}){
 return <div className="min-w-0"><p className="text-[10px] uppercase tracking-wider text-muted">{label}</p><p className="font-mono text-sm tabular-nums">{now?new Intl.DateTimeFormat("en-GB",{timeZone:zone,hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(now):"—"}</p></div>
}
export default function TerminalClient({data,strategies}:{data:Record<Asset,InstitutionalTerminal|null>;strategies:StrategyLab|null}){
 const pref=useSyncExternalStore(subscribe,readPrefs,()=>"XAUUSD:daily:both");
 const parts=pref.split(":");
 const asset:Asset=parts[0]==="NQ"?"NQ":"XAUUSD";
 const frame:Frame=["5m","15m","1h","4h","daily","weekly","monthly"].includes(parts[1])?parts[1] as Frame:"daily";
 const focused=parts[2]==="focused";
 const select=(a:Asset,f:Frame,focus=focused)=>savePrefs(a+":"+f+":"+(focus?"focused":"both"));
 const router=useRouter();
 const [now,setNow]=useState(0),[compare,setCompare]=useState(false);
 useEffect(()=>{const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[]);
 useEffect(()=>{const load=()=>{if(!document.hidden)router.refresh()};const timer=setInterval(load,60000);document.addEventListener("visibilitychange",load);return()=>{clearInterval(timer);document.removeEventListener("visibilitychange",load)}},[router]);
 const t=data[asset];const time=now||Date.parse(t?.checked_at??data.XAUUSD?.checked_at??data.NQ?.checked_at??"")||0;
 const quote=useGoldBid(!focused||asset==="XAUUSD");
 const gold=liveBid(quote,now);
 const ready=radarReady(t?.intraday_models,time);
 const candidate=t?.candidate&&time<Date.parse(t.candidate.expires_at)?t.candidate:null;
 const last=t?.series[frame]?.at(-1);
 const desk=t?.desk?.report;
 const clock=now||0;
 const other:Asset=asset==="XAUUSD"?"NQ":"XAUUSD";const otherData=data[other];
 const otherChart=otherData?{...otherData.workspace,bars:otherData.series[frame]??[],zones:frame==="daily"?otherData.workspace.zones:[],targets:frame==="daily"?otherData.workspace.targets:[],structure:frame==="daily"?otherData.workspace.structure:[]}:null;
 const chart=t?{...t.workspace,bars:t.series[frame]??[],zones:frame==="daily"?t.workspace.zones:[],targets:frame==="daily"?t.workspace.targets:[],structure:frame==="daily"?t.workspace.structure:[]}:null;
 return <div className="mx-auto max-w-[1920px] space-y-5">
 <header className="workspace-enter flex flex-wrap items-center justify-between gap-4 pb-1"><div><p className="terminal-badge"><Activity size={15} aria-hidden="true"/> Market intelligence infrastructure</p><h1 className="terminal-title mt-3 font-display text-2xl tracking-tight sm:text-[34px]">Institutional <em>market</em> terminal</h1><p className="mt-1 text-xs text-muted">Price action, institutional context and model evidence — one workspace.</p></div><div className="flex flex-wrap gap-2"><button onClick={()=>router.refresh()} className="flex items-center gap-2 rounded-lg border border-border bg-panel px-3 py-2.5 text-xs hover:text-gold"><RefreshCw size={14}/>Refresh data</button><Link href="/broker-terminal" className="flex items-center gap-1.5 rounded-lg border border-border bg-panel px-3 py-2.5 text-xs">Gold terminal<ArrowUpRight size={13}/></Link><Link href="/nasdaq-terminal" className="flex items-center gap-1.5 rounded-lg border border-border bg-panel px-3 py-2.5 text-xs">Nasdaq terminal<ArrowUpRight size={13}/></Link><Link href="/continuous-learning" className="flex items-center gap-1.5 rounded-lg bg-gold px-3 py-2.5 text-xs font-semibold text-bg"><BrainCircuit size={14}/>Learning evidence</Link></div></header>
 <section className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl border border-border bg-panel px-4 py-3 sm:grid-cols-4"><Clock now={clock} zone="UTC" label="UTC"/><Clock now={clock} zone="Europe/London" label="London"/><Clock now={clock} zone="America/New_York" label="New York"/><Clock now={clock} zone="Asia/Tokyo" label="Tokyo"/><p className="col-span-full text-[10px] text-muted">Market clocks are for reference. Charts use completed candles. The broker bid is separate from chart and model prices.</p></section>
 <section aria-label="Instrument watchlist" className="grid gap-3 sm:grid-cols-2">
 {(focused?[asset]:["XAUUSD","NQ"] as Asset[]).map(a=>{
   const d=data[a];
   const daily=d?.series.daily.at(-1);
   const recent=latestClose(d?.series,time);
   const bid=a==="XAUUSD"?gold:null;
   const waiting=a==="XAUUSD"&&quote!==undefined&&!bid;
   const showIntraday=recent&&(!daily||recent.end>=Date.parse(daily.datetime.slice(0,10)+"T00:00:00Z"));
   return <button key={a} type="button" onClick={()=>select(a,frame)} aria-pressed={asset===a}
     className={"relative min-w-0 rounded-xl border p-4 text-left transition-colors "+(asset===a?"border-gold/60 bg-gold/[.07]":"border-border bg-panel hover:border-gold/40")}>
     <div className="flex flex-wrap justify-between gap-2 text-xs">
       <span className="flex items-center gap-2 font-medium"><Activity size={15} className="text-gold"/>{labels[a]}</span>
       <span className="rounded-full border border-border bg-bg/50 px-2 py-0.5 text-[10px] uppercase text-gold">{d?.workspace.primary_bias??"unavailable"}</span>
     </div>
     <p className="mt-3 font-mono text-2xl tabular-nums">{format(bid?.price??(showIntraday?recent.price:daily?.close))}</p>
     {bid&&<p className="mt-1 text-xs text-positive">{bid.label}</p>}
     {waiting&&<p className="mt-1 text-xs text-gold">No fresh MT5 bid</p>}
     <p className={"mt-1 text-xs "+(showIntraday&&!recent.stale?"text-muted":"text-gold")}>
       {showIntraday?(bid?format(recent.price)+" · ":"")+recent.label:recent?"Last intraday close · "+recent.label:"Intraday price unavailable"}
     </p>
     <p className="mt-1 text-[11px] text-muted">{daily?"Daily close · "+format(daily.close)+" · "+daily.datetime.slice(0,10):"Daily close unavailable"}</p>
   </button>
 })}
 </section>
 <div className="flex flex-wrap justify-between gap-2 text-xs"><div className="flex gap-2"><button onClick={()=>select("XAUUSD",frame)} className="rounded border border-border px-2 py-1">Gold</button><button onClick={()=>select("NQ",frame)} className="rounded border border-border px-2 py-1">QQQ proxy</button></div><button type="button" aria-pressed={compare} className="rounded border border-border px-2 py-1 text-gold" onClick={()=>setCompare(v=>!v)}>{compare?"Single chart":"Linked charts"}</button><button onClick={()=>select(asset,frame,!focused)} className="text-gold">{focused?"Show both watchlist instruments":"Focus selected instrument"}</button></div>
 {!t?<p className="rounded border border-border bg-panel p-4 text-sm text-muted">Terminal data unavailable for this instrument. No setup can be verified.</p>:<>
 <div className="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_minmax(280px,320px)]">
 <section className="terminal-panel"><div className="terminal-panel-heading"><div><h2 className="flex items-center gap-2 font-display text-lg"><LineChart size={18} className="text-gold"/>{labels[asset]}</h2><p className="text-xs text-muted">{chartLabel(last,frame,time)}</p></div><div className="flex flex-wrap gap-1">{(["5m","15m","1h","4h","daily","weekly","monthly"] as Frame[]).map(f=><button key={f} onClick={()=>select(asset,f)} className={"rounded border px-2 py-1 text-xs "+(frame===f?"border-gold text-gold":"border-border text-muted")}>{f}</button>)}</div></div><div className={"p-2 sm:p-3 "+(compare?"grid gap-3 xl:grid-cols-2":"")}>{chart&&!chart.bars.length&&<p className="p-4 text-sm text-muted">No completed {frame} candles available. Select another interval or refresh data.</p>}{chart&&chart.bars.length>0&&<div className="min-w-0"><PriceChart key={asset+frame} data={chart} frame={frame} signal={candidate} syncGroup={compare?"institutional-compare":undefined}/></div>}{compare&&<div className="min-w-0 border-t border-border pt-2 xl:border-l xl:border-t-0 xl:pl-2 xl:pt-0"><p className="mb-2 text-xs text-muted">{labels[other]} · {chartLabel(otherChart?.bars.at(-1),frame,time)}</p>{otherChart?.bars.length?<PriceChart key={other+frame} data={otherChart} frame={frame} syncGroup="institutional-compare"/>:<p className="text-xs text-muted">Comparison data unavailable.</p>}</div>}</div><p className="border-t border-border px-4 py-2 text-xs text-muted">{frame==="daily"?"Daily structure and liquidity overlays.":"Completed selected-period candles; daily overlays intentionally hidden."}</p></section>
 <section className="space-y-3 rounded-xl border border-border bg-panel p-4"><div className="flex items-center justify-between"><h2 className="font-display text-lg">Opportunity monitor</h2><span className="rounded-full border border-border bg-bg px-2 py-1 text-[10px] text-muted">RESEARCH</span></div><p className="text-xs text-muted">Candidate from the stored price-first desk, not a Telegram delivery or live order.</p>{candidate?<><div className="rounded border border-gold/50 bg-gold/10 p-3"><p className="text-xs uppercase tracking-wider text-gold">{candidate.direction} · Grade {candidate.grade}</p><p className="mt-2 font-mono text-xl">{format(candidate.entry)}</p><p className="text-xs text-muted">Entry reference · expires {candidate.expires_at.slice(11,16)} UTC</p></div><div className="grid grid-cols-2 gap-2 text-xs"><div className="rounded border border-border p-2"><p className="text-muted">Adverse entry limit</p><p className="font-mono">{format(candidate.entry_limit)}</p></div><div className="rounded border border-border p-2"><p className="text-muted">Structural stop</p><p className="font-mono text-negative">{format(candidate.stop)}</p></div></div>{candidate.targets.map((x,i)=><div key={i} className="flex justify-between border-b border-border py-1 text-xs"><span>TP{i+1} · {x.rr}R</span><span className="font-mono text-positive">{format(x.price)}</span></div>)}<p className="text-xs text-muted">Nominal R:R excludes spread and execution costs. {candidate.model_status.replace(/_/g," ")}.</p></>:<div className="rounded border border-border p-3 text-sm"><p>No qualified fresh candidate.</p><p className="mt-1 text-xs text-muted">The engine abstains if structure, price coverage, target geometry or quote freshness is inadequate.</p></div>}<div className="border-t border-border pt-3 text-xs"><p>Desk thesis: <span className="uppercase text-gold">{desk?.bias??"unavailable"}</span></p><p className="mt-1 text-muted">Observation {t.desk?.observation_date??"—"} · Grade {desk?.setup_grade??"—"}</p><p className="mt-2">{desk?.chief_strategist.support.join(" · ")||"No confirmed supporting evidence."}</p><p className="mt-1 text-muted">Conflicts: {desk?.chief_strategist.conflicts.join(" · ")||"None recorded"}</p></div><Link href="/research-desk" className="text-xs text-gold">Open research desk →</Link></section>
 </div>
 <div className="grid gap-4 lg:grid-cols-3">
 <section className="rounded border border-border bg-panel p-4"><h2 className="flex items-center gap-2 font-display text-lg"><Layers3 size={17} className="text-gold"/>Liquidity map</h2>{t.workspace.targets.slice(0,6).map((x,i)=><div key={i} className="mt-2 flex justify-between gap-2 border-b border-border pb-2 text-xs"><span>{x.side.replace(/_/g," ")} · {x.classification}</span><span className="font-mono">{format(x.level)} · {x.distance_pct}%</span></div>)}{!t.workspace.targets.length&&<p className="mt-2 text-xs text-muted">No mapped targets.</p>}<p className="mt-3 text-xs text-muted">Daily close invalidation: {format(t.workspace.setup.invalidation)}</p><Link href="/ict-workspace" className="mt-2 inline-block text-xs text-gold">Advanced ICT →</Link></section>
 <section className="rounded border border-border bg-panel p-4"><h2 className="flex items-center gap-2 font-display text-lg"><BrainCircuit size={17} className="text-gold"/>Learning command</h2><p className="mt-2 text-xs text-muted">Frozen challenger · {t.learning.forward_cohorts} completed forward cohorts / {t.learning.forward_steps} evaluated steps</p><p className="mt-3 text-sm">Historical diagnostic: {format(t.learning.latest?.historical.candidate_mean_pct)}% / step</p><p className="mt-1 text-xs text-muted">Baseline {format(t.learning.latest?.historical.baseline_mean_pct)}% · Forward {t.learning.latest?.forward?.status.replace(/_/g," ")??"collecting"}</p><p className="mt-3 text-xs text-muted">Production direction remains controlled by the price-first policy. No automatic promotion.</p><Link href="/continuous-learning" className="mt-2 inline-block text-xs text-gold">Inspect learning cohorts →</Link></section>
 <section className="rounded border border-border bg-panel p-4"><h2 className="flex items-center gap-2 font-display text-lg"><ShieldCheck size={17} className="text-gold"/>Data & session risk</h2><p className="mt-2 text-xs text-muted">Checked {t.checked_at.slice(0,16).replace("T"," ")} UTC</p>{t.data_status.sources.map(s=><div key={s.source} className="mt-1 flex justify-between gap-2 text-xs"><span>{s.source.replace(/_/g," ")} <span className="text-muted">{s.as_of?.slice(0,10)??"—"}</span></span><span className={s.state==="recent"?"text-positive":"text-negative"}>{s.state}</span></div>)}<p className="mt-3 text-xs text-muted">Macro/news are context only. Calendar age is not proof of valid executable prices.</p></section>
 </div></>}
 <section className="rounded-xl border border-border bg-panel p-4"><h2 className="font-display text-lg">Intraday strategy radar</h2><p className="mt-1 text-xs text-muted">Experimental 15m ICT-inspired patterns · {ready?"Recent 15m close":t?.intraday_models?.observed_at?"Stale or unverified 15m data":"15m data unavailable"}{t?.intraday_models?.observed_at?" · "+t.intraday_models.observed_at.slice(0,16).replace("T"," ")+" UTC":""} · Research only.</p><div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{t?.intraday_models?.models.map(name=>{const p=ready&&t.intraday_models?.candidates.find(x=>x.model===name);return <article key={name} className="rounded-lg border border-border bg-bg/50 p-3"><p className="text-xs font-semibold capitalize">{name.replace(/_/g," ")}</p><p className="mt-1 text-xs text-muted">{p?p.direction.toUpperCase()+" · "+p.rr+"R · "+p.reason:ready?"No qualifying pattern":"Waiting for fresh candles"}</p>{p&&<p className="mt-1 font-mono text-[11px]">Ref {format(p.entry)} / SL {format(p.stop)} / TP {format(p.target)}</p>}</article>})}</div><Link className="mt-3 inline-block text-xs text-gold" href="/intraday-research">Intraday discovery & scan controls →</Link></section>
 <section className="rounded border border-border bg-panel p-4"><div className="flex justify-between gap-2"><h2 className="font-display text-lg">Simulated risk centre</h2><Link href="/strategy-lab" className="text-xs text-gold">Strategy laboratory →</Link></div><div className="mt-3 grid gap-3 lg:grid-cols-3">{strategies?.portfolios.map(p=><div key={p.strategy} className="rounded border border-border p-3"><p className="text-xs text-muted">{p.strategy.replace(/_/g," ")}</p><p className="mt-1 font-mono text-lg">${format(p.metrics.realized_equity)}</p><p className="mt-1 text-xs">Open {p.metrics.open} · Pending {p.metrics.pending} · Reserved ${format(p.metrics.reserved_notional)}</p><p className="mt-1 text-xs text-muted">Realized drawdown {format(p.metrics.realized_drawdown_pct)}%</p></div>)??<p className="text-xs text-muted">Portfolio data unavailable.</p>}</div></section>
 <section className="flex flex-wrap gap-2">{[["/academy","AI academy"],["/market-replay","Market replay"],["/institutional","Institutional macro"],["/news","Economic calendar"],["/admin","Telegram & admin"]].map(([href,label])=><Link key={href} href={href} className="rounded border border-border bg-panel px-3 py-2 text-xs">{label} →</Link>)}</section>
 </div>
}
