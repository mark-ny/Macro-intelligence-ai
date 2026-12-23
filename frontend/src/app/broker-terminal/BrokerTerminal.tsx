"use client";
import ProviderHealth from "./ProviderHealth";
import {useState,useEffect,useCallback} from "react";
import Link from "next/link";
import {createClient} from "@/lib/supabase/client";
import BrokerResearchTools from "./BrokerResearchTools";
import {PriceChart,type FormingBar} from "../ict-workspace/PriceChart";
import type {IctWorkspace} from "@/lib/apiClient";
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const frames=["M1","M5","M15","M30","H1","H4","D1","W1","MN1"] as const;
type Frame=typeof frames[number];
type Quote={bid:number;ask:number;spread:number;timestamp:string;age_seconds:number;fresh:boolean};
type Stream={state:string;diagnostic:string|null;quotes:Record<string,Quote>;forming?:Record<string,Partial<Record<Frame,FormingBar>>>};
type Job={symbol:string;timeframe:string;status:string;target_start:string;cursor_at:string;last_result:Record<string,unknown>};
type Status={session_evidence?:Record<string,{observed_state:string;conflict:boolean}>;rest_references?:Record<string,{state:string;bid:number|null;ask:number|null;received_at:string;fresh:false}|null>;recovery?:{state:string;last_error?:string|null;retry_after_seconds:number;read_retry_after_seconds?:number;credential_configured:boolean;session_login_configured?:boolean;enabled:boolean;last_connected_at?:string|null};session_calendars?:Record<string,{state:string;mode:string;next_open?:string|null}>;continuity?:Record<string,{live_failover:string;last_completed_reference?:{close:number;completed_at:string;age_seconds:number}|null}>;configured:boolean;enabled:boolean;stream_enabled:boolean;history_enabled:boolean;symbols:string[];stream:Stream;jobs:Job[]};
type Quality={provider:string;symbol:string;timeframe:string;valid_completed_bars:number;invalid_bars:number;duplicate_timestamps:number;age_seconds:number|null;confirmed_session_gaps:number;unclassified_gaps:number;calendar_state:string};
type Source="broker"|"sampled_bid"|"twelve_data";
type History={research_bars?:Partial<Record<Source,IctWorkspace["bars"]>>;symbol:string;timeframe:string;bars:IctWorkspace["bars"];job:Job|null;integrity?:{possible_gap_windows:number;latest_completed_open:string|null;basis:string;scope:string;synthetic:false}};
type Overlays=Pick<IctWorkspace,"zones"|"targets"|"structure">;
type RadarOverlay={current:{symbol?:string;as_of?:string;overlays?:Overlays}};
type Discovery={account:{demo:boolean;broker:string;hot:boolean};symbols:string[];missing_symbols:string[]};
async function request(path:string,method="GET",signal?:AbortSignal){
 const {data:{session}}=await createClient().auth.getSession();
 if(!session)throw Error("Administrator sign-in required");
 const response=await fetch(BASE+"/api/broker-data/admin/"+path,{method,headers:{Authorization:"Bearer "+session.access_token},cache:"no-store",signal});
 if(!response.ok){const body=await response.json().catch(()=>({}));throw Error(typeof body.detail==="string"?body.detail:"Broker request failed ("+response.status+")")}
 return response;
}
export default function BrokerTerminal(){
 const [source,setSource]=useState<Source>("broker");
 const [status,setStatus]=useState<Status|null>(null),[stream,setStream]=useState<Stream|null>(null);
 const [symbol,setSymbol]=useState(""),[frame,setFrame]=useState<Frame>("M15"),[history,setHistory]=useState<History|null>(null);
 const [discovery,setDiscovery]=useState<Discovery|null>(null),[search,setSearch]=useState(""),[notice,setNotice]=useState(""),[busy,setBusy]=useState(false);
 const [streamError,setStreamError]=useState(false);
 const [quality,setQuality]=useState<Quality[]|null>(null);
 const [spot,setSpot]=useState<{state:string;date?:string;close?:number}|null>(null);
 const [overlay,setOverlay]=useState<RadarOverlay["current"]|null>(null);
 const refreshStatus=useCallback(async()=>{const s:Status=await (await request("status")).json();setStatus(s);setSymbol(v=>s.symbols.includes(v)?v:s.symbols[0]??"");},[]);
 useEffect(()=>{
   const controller=new AbortController();
   let pending=false;
   const load=()=>{if(pending||document.hidden)return;pending=true;request("status","GET",controller.signal)
     .then(response=>response.json())
     .then((s:Status)=>{
       if(controller.signal.aborted)return;
       setStatus(s);
       setSymbol(v=>s.symbols.includes(v)?v:s.symbols[0]??"");
     })
     .catch(e=>{
       if(!controller.signal.aborted)setNotice(e instanceof Error?e.message:"Broker status unavailable");
     }).finally(()=>{pending=false})};
   load();const timer=setInterval(load,60000);document.addEventListener("visibilitychange",load);
   return()=>{controller.abort();clearInterval(timer);document.removeEventListener("visibilitychange",load)};
 },[]);
 useEffect(()=>{
   if(!status?.configured)return;
   const controller=new AbortController();
   const load=()=>request("radar","GET",controller.signal).then(r=>r.json()).then((v:RadarOverlay)=>{if(!controller.signal.aborted)setOverlay(v.current)}).catch(()=>{if(!controller.signal.aborted)setOverlay(null)});
   void load();const timer=setInterval(load,30000);
   return()=>{controller.abort();clearInterval(timer)};
 },[status?.configured]);
 const selected=symbol?new URLSearchParams({symbol,timeframe:frame}).toString():"";
 useEffect(()=>{if(!selected||!status?.configured)return;const ctl=new AbortController();
   let pending=false;const load=async()=>{if(pending||document.hidden)return;pending=true;try{const h=await (await request("candles?"+selected,"GET",ctl.signal)).json();if(!ctl.signal.aborted)setHistory(h)}catch(e){if(!ctl.signal.aborted)setNotice(e instanceof Error?e.message:"Stored candles unavailable")}finally{pending=false}};
   void load();const timer=setInterval(load,20000);document.addEventListener("visibilitychange",load);return()=>{ctl.abort();clearInterval(timer);document.removeEventListener("visibilitychange",load)};
 },[selected,status?.configured]);
 useEffect(()=>{
   if(!status?.configured||!status.stream_enabled)return;
   const ctl=new AbortController();
   async function consume(){
      while(!ctl.signal.aborted){
        try{
          const res=await request("stream","GET",ctl.signal);
          if(!res.body)throw Error("No stream");
          const reader=res.body.getReader(),decoder=new TextDecoder();let buffer="";
          try{
           while(!ctl.signal.aborted){
             const {done,value}=await reader.read();if(done)break;
             buffer+=decoder.decode(value,{stream:true});
             if(buffer.length>100000)throw Error("Oversized stream frame");
             const parts=buffer.split("\n\n");buffer=parts.pop()??"";
             for(const event of parts){if(event.startsWith("data: ")){setStream(JSON.parse(event.slice(6)));setStreamError(false)}}
           }
          }finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
        }catch{if(!ctl.signal.aborted)setStreamError(true)}
        if(!ctl.signal.aborted){setStreamError(true);await new Promise(r=>setTimeout(r,3000))}
      }
   }
   void consume();return()=>ctl.abort();
 },[status?.configured,status?.stream_enabled]);
 async function action(kind:"discover"|"backfill"|"recent"|"repair-gap"){
   setBusy(true);setNotice("");
   try{
      if(kind==="discover"){const d:Discovery=await (await request("discover")).json();setDiscovery(d);setNotice("Verified MT5 demo; "+d.symbols.length+" discovered broker symbols.")}
      else{
        const r=await (await request(kind+"?"+selected,"POST")).json();
        setNotice("History: "+r.state+(typeof r.recovered_intervals==="number"?" · "+r.recovered_intervals+" genuine candles recovered":typeof r.count==="number"?" · "+r.count+" completed bars":"")+(r.truncated?" · partial provider coverage":"")+(r.asset_errors?" · "+Object.values(r.asset_errors).join(", "):""));
        setHistory(await (await request("candles?"+selected)).json());
      }
      await refreshStatus();
   }catch(e){setNotice(e instanceof Error?e.message:"Request failed")}
   finally{setBusy(false)}
 }
 async function operatorAction(kind:"connection-check"|"reconnect"|"provider-quality"){
   setBusy(true);setNotice("");
   try{
     const v=await (await request(kind,kind==="reconnect"?"POST":"GET")).json();
     if(kind==="provider-quality"){setQuality(v.reports);setSpot(v.spot_reference??null);setNotice("Stored native candle audit completed. No independent feed entitlement is implied.")}
     else{setNotice("Broker session: "+v.state+(v.recovery?.last_error?" · "+v.recovery.last_error:""));await refreshStatus()}
   }catch(e){setNotice(e instanceof Error?e.message:"Operator request failed")}finally{setBusy(false)}
 }
 const current=history?.symbol===symbol&&history?.timeframe===frame?history:null;
 const quote=!streamError&&stream?.state==="subscribed"?stream.quotes[symbol]:undefined;
 const rest=!quote?.fresh?status?.rest_references?.[symbol]:null;
 const session=status?.session_evidence?.[symbol];
 const activeSource=source!=="broker"&&current?.research_bars?.[source]!==undefined?source:"broker";
 const native=activeSource==="broker";
 const displayed=(native?current?.bars:current?.research_bars?.[activeSource])??[];
 const chartOverlays=native&&frame==="M15"&&overlay?.symbol===symbol?overlay.overlays:undefined;
 const chart:Pick<IctWorkspace,"asset"|"bars"|"zones"|"targets"|"structure">={asset:native?symbol:symbol+"-"+activeSource,bars:displayed,zones:chartOverlays?.zones??[],targets:chartOverlays?.targets??[],structure:chartOverlays?.structure??[]};
 const fmt=(v:number|undefined)=>v===undefined?"—":v.toLocaleString(undefined,{maximumFractionDigits:8});
 const btn="rounded border border-border bg-bg px-3 py-2 text-xs hover:border-gold disabled:opacity-40";
 return <div className="space-y-4">
 <ProviderHealth provider="tickerall"/>
 <header className="flex flex-wrap items-end justify-between gap-3 border-b border-border pb-4"><div><p className="text-xs uppercase tracking-widest text-gold">Private / TickerAll / MT5 demo</p><h1 className="text-2xl font-semibold">Gold market terminal</h1><p className="mt-1 text-xs text-muted">Gold MT5 demo · Nasdaq research uses the separate MarginPad terminal.</p></div><div className="flex gap-2"><Link href="/gold-lab" className={btn}>Gold AI & demo lab</Link><Link href="/nasdaq-terminal" className={btn}>Nasdaq terminal</Link><Link href="/" className={btn}>← Institutional terminal</Link></div></header>
 <section className="rounded-xl border border-border bg-panel p-4"><h2 className="font-semibold">Connection and instrument mapping</h2><p className="mt-2 text-xs text-muted">Connect your MT5 demo through TickerAll, then configure the API key and account ID in Render. Check demo order status in the Gold lab. Reconnect a cooled broker session in TickerAll if automatic recovery requires operator action. Demo credentials are managed in Render, never entered into this browser. Configure TICKERALL_DEMO_LOGIN and TICKERALL_DEMO_SERVER for the alternative session recovery method.</p><p className="mt-2 text-sm">{status?.configured?"Credentials configured (not proof of connectivity)":status?.enabled?"Configuration incomplete":"Integration disabled or unavailable"} · stream {status?.stream_enabled?"enabled":"off"} · scheduled history {status?.history_enabled?"enabled":"off"}</p>{status?.recovery&&<div className="mt-3 rounded-lg border border-border p-3 text-xs"><p>Recovery: {status.recovery.state} · {status.recovery.enabled?"automatic recovery enabled":"manual recovery"} · {status.recovery.credential_configured?"demo credential configured":"demo credential not configured"} · {status.recovery.session_login_configured?"alternative session login configured":"alternative session login not configured"}</p>{status.recovery.last_error&&<p className="mt-1 text-muted">Last failure: {status.recovery.last_error} · Retry after {status.recovery.retry_after_seconds}s</p>}{!!status.recovery.read_retry_after_seconds&&<p className="mt-1 text-muted">Provider read cooldown: {status.recovery.read_retry_after_seconds}s</p>}</div>}{symbol&&status?.session_calendars?.[symbol]&&<p className="mt-2 text-xs text-muted">Session: {status.session_calendars[symbol].state} ({status.session_calendars[symbol].mode})</p>}{symbol&&status?.continuity?.[symbol]?.last_completed_reference&&<p className="mt-2 text-xs text-muted">Historical reference: {status.continuity[symbol].last_completed_reference?.close} · {status.continuity[symbol].last_completed_reference?.completed_at} · not a live quote. Equivalent independent feed not verified.</p>}<div className="mt-3 flex flex-wrap gap-2"><button className={btn} disabled={busy||!status?.configured} onClick={()=>void operatorAction("connection-check")}>Check session without reconnect</button><button className={btn} disabled={busy||!status?.configured||!status.recovery?.enabled||!status.recovery?.credential_configured||!!status.recovery?.retry_after_seconds||!!status.recovery?.read_retry_after_seconds} onClick={()=>void operatorAction("reconnect")}>Recover demo session</button><button className={btn} disabled={busy} onClick={()=>void operatorAction("provider-quality")}>Audit stored market data</button><a className={btn} href="https://dashboard.render.com/web/srv-dc83hk59fdbs73cqpo5g/env" target="_blank" rel="noopener noreferrer">Manage broker secrets securely in Render</a><button className={btn} disabled={busy||!status?.configured} onClick={()=>void action("discover")}>Test connection & discover symbols</button><button className={btn} disabled={busy} onClick={()=>void refreshStatus().catch(e=>setNotice(e.message))}>Refresh status</button></div><p role="status" className="mt-2 text-xs text-muted">{notice}</p>{quality&&<div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr><th>Native dataset</th><th>Valid bars</th><th>Invalid / duplicate</th><th>Confirmed / unclassified gaps</th><th>Calendar</th></tr></thead><tbody>{quality.map(q=><tr key={q.provider+q.symbol+q.timeframe}><td>{q.provider} · {q.symbol} · {q.timeframe}</td><td>{q.valid_completed_bars}</td><td>{q.invalid_bars} / {q.duplicate_timestamps}</td><td>{q.confirmed_session_gaps} / {q.unclassified_gaps}</td><td>{q.calendar_state}</td></tr>)}</tbody></table><p className="mt-2 text-muted text-xs">Stored bars only. Unclassified gaps are not proven missing data. No equivalent independent feed or CME NQ verification.</p>{spot&&<p className="mt-2 text-xs text-muted">Twelve Data independent daily XAU/USD reference: {spot.close===undefined?spot.state:spot.close+" · "+spot.date+" · "+spot.state}. Display only; session alignment unverified, not a live broker quote.</p>}</div>}
 {discovery&&<div className="mt-3 rounded border border-border p-3"><p className="text-xs text-positive">Verified demo account · {discovery.symbols.length} symbols</p>{!!discovery.missing_symbols.length&&<p className="text-xs text-negative">Not on broker: {discovery.missing_symbols.join(", ")}</p>}<input aria-label="Filter broker symbols" placeholder="Search native Gold symbols e.g. XAUUSDm, GOLD" value={search} onChange={e=>setSearch(e.target.value)} className="mt-2 w-full rounded border border-border bg-bg px-3 py-2 text-sm"/><div className="mt-2 max-h-40 overflow-auto font-mono text-xs">{discovery.symbols.filter(s=>s.toLowerCase().includes(search.toLowerCase())).slice(0,200).join(" · ")||"No matches"}</div><p className="mt-2 text-xs text-muted">Use the exact Gold broker name in TICKERALL_GOLD_SYMBOL. Nasdaq has its own MarginPad terminal and dataset. Contract specifications and instrument type must be verified separately with the broker.</p></div>}
 </section>
 <section className="rounded-xl border border-border bg-panel p-4"><div className="flex flex-wrap items-center gap-2"><select aria-label="Broker instrument" value={symbol} disabled={busy} onChange={e=>setSymbol(e.target.value)} className={btn}><option value="">Select configured symbol</option>{status?.symbols.map(s=><option key={s} value={s}>{s}</option>)}</select>{frames.map(f=><button key={f} className={btn+(frame===f?" text-gold border-gold":"")} disabled={busy} onClick={()=>setFrame(f)}>{f}</button>)}</div>
 <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">{[["Bid",fmt(quote?.bid)],["Ask",fmt(quote?.ask)],["Spread (price units)",fmt(quote?.spread)],["Stream",streamError?"Reconnecting":quote?.fresh?"Fresh quote":stream?.state??"Unavailable"]].map(([label,value])=><div key={label} className="rounded border border-border bg-bg p-3"><p className="text-xs text-muted">{label}</p><p className="mt-1 font-mono text-sm">{value}</p></div>)}</div><p className="mt-2 text-xs text-muted">Quote time: {quote?.timestamp??"—"} · {quote&&!quote.fresh?"Stale; not executable":stream?.diagnostic??"Bid/ask observations, not orders."}</p>
 {session&&<p className="mt-2 text-xs text-muted">Observed session evidence: {session.observed_state}{session.conflict?" · Schedule conflicts with observed broker tick; review required":""}. Future sessions are not inferred.</p>}{rest&&<div className="mt-2 rounded border border-border p-3 text-xs"><p>Same-account REST backup · {rest.state}</p><p>Bid {fmt(rest.bid??undefined)} · Ask {fmt(rest.ask??undefined)} · received {rest.received_at}</p><p className="text-muted">Provider tick time unavailable. Display only; no fresh quote, orders, alerts or training.</p></div>}{current?.research_bars&&<div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
 <label htmlFor="gold-source">Chart source</label>
 <select id="gold-source" className={btn} value={activeSource} onChange={e=>setSource(e.target.value as Source)}>
 <option value="broker">MT5 history</option>
 {current.research_bars.sampled_bid&&<option value="sampled_bid">Sampled bid ticks</option>}
 {current.research_bars.twelve_data&&<option value="twelve_data">Twelve Data · XAU/USD</option>}
 </select>
 <span className="text-muted">Last bar open · {displayed.length?new Date(displayed[displayed.length-1].datetime).toUTCString():"Awaiting complete bars"}</span>
 {!native&&<span className="text-gold">Research only · Broker quotes and controls are separate.</span>}
 </div>}<div className="mt-3"><PriceChart key={symbol+frame+activeSource} data={chart} frame={frame} mt5 liveQuote={native&&quote?.fresh?quote.bid:null} forming={native&&quote?.fresh?stream?.forming?.[symbol]?.[frame]??null:null}/></div><p className="mt-2 text-xs text-muted">{native?"M15 overlays represent heuristic structure and liquidity from completed broker candles. Live bid ticks form a provisional candle automatically. Completed broker candles replace it; provisional candles are never stored or trained on. The viewed timeframe syncs automatically. Daily and longer candles have a conservative completion buffer.":activeSource==="sampled_bid"?"Completed bid observations only. Intervals with tick gaps over 30 seconds are discarded.":"Independent 15-minute spot candles. Prices may differ from your broker."}</p>
 {current?.integrity&&<p className="mt-2 text-xs text-muted">Native data integrity: {current.integrity.possible_gap_windows} possible recovery windows in displayed candles · latest native open {current.integrity.latest_completed_open??"unavailable"}. Market closures are not confirmed missing data. No synthetic candles.</p>}
  <div className="mt-3 flex flex-wrap gap-2"><button className={btn} disabled={busy||!symbol||!status?.configured} onClick={()=>void action("recent")}>Sync recent candles</button><button className={btn} disabled={busy||!symbol||!status?.configured} onClick={()=>void action("repair-gap")}>Repair missing candles</button><button className={btn} disabled={busy||!symbol||!status?.configured} onClick={()=>void action("backfill")}>Download next history window</button></div>
 <p className="mt-2 text-xs text-muted">{displayed.length} completed bars displayed · History cursor {current?.job?.cursor_at??"not started"} · {current?.job?.status??"pending setup"}</p></section>
 <BrokerResearchTools key={symbol} symbol={symbol}/>
 <section className="rounded-xl border border-border bg-panel p-4"><h2 className="font-semibold">Historical collection jobs</h2><p className="mt-1 text-xs text-muted">Scheduled backfills run without user interaction, are bounded and resumable; partial windows do not advance the cursor. Native Gold learning uses a separate research dataset in the Gold AI lab.</p>{status?.jobs.map(j=><div key={j.symbol+j.timeframe} className="mt-2 border-b border-border pb-2 text-xs"><span className="font-medium">{j.symbol} · {j.timeframe} · {j.status}</span><p className="text-muted">Cursor {j.cursor_at} · target {j.target_start}</p></div>)}</section>
 </div>
}
