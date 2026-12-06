"""Bounded private research tools shared by web and Telegram. No execution."""
import asyncio
from datetime import datetime,timezone,timedelta
from math import isfinite
from app.services import tickerall_service as gold,marginpad_service as mp
ASSETS=("XAUUSD","NAS100")
LABELS={"XAUUSD":"TickerAll MT5 demo Gold","NAS100":"MarginPad NAS100 index (not CME futures)"}

def asset_name(value):
    return {"gold":"XAUUSD","xauusd":"XAUUSD","nasdaq":"NAS100","nas100":"NAS100","nq":"NAS100"}.get(value.lower())

def native_rows(asset,frame="M15",limit=120):
    from app.services import gold_broker_learning as gl
    if asset=="XAUUSD" and gold.configured() and gl.symbol():return gl.read(frame,limit)
    if asset=="NAS100" and mp.enabled():return mp.rows(frame,limit)
    return []

def completed(rows,now,minutes):
    found={};conflicts=set()
    for b in rows:
        try:
            t=gold.parse(b["datetime"]);o,h,l,c=(float(b[k]) for k in ("open","high","low","close"))
            if t+timedelta(minutes=minutes)>now or not all(isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:continue
            row={"datetime":t.isoformat(),"open":o,"high":h,"low":l,"close":c}
            if t in found and found[t]!=row:conflicts.add(t)
            found[t]=row
        except (KeyError,TypeError,ValueError,AttributeError,gold.FeedError):continue
    return [v for _,v in sorted(found.items()) if _ not in conflicts]

def frame_view(rows,now,minutes):
    rows=completed(rows,now,minutes)
    if len(rows)<20:return {"state":"insufficient_history","bars":len(rows)}
    window=rows[-20:];last=window[-1];start=window[0];age=(now-gold.parse(last["datetime"])-timedelta(minutes=minutes)).total_seconds()/60
    previous=window[:-1];hi=max(b["high"] for b in previous);lo=min(b["low"] for b in previous)
    bias="up" if last["close"]>start["close"] else "down" if last["close"]<start["close"] else "flat"
    return {"state":"recent" if age<=2*minutes else "stale","as_of":last["datetime"],"age_minutes":round(age,1),"close":last["close"],"window_high":hi,"window_low":lo,"direction":bias,"close_break_above":last["close"]>hi,"close_break_below":last["close"]<lo,"upper_sweep_candidate":last["high"]>hi and last["close"]<hi,"lower_sweep_candidate":last["low"]<lo and last["close"]>lo}

async def desk(asset):
    if asset not in ASSETS:raise ValueError("Unsupported asset")
    now=datetime.now(timezone.utc)
    results=await asyncio.gather(*(asyncio.to_thread(native_rows,asset,f,80) for f in ("M15","H1","H4")),return_exceptions=True)
    views={f:frame_view(r,now,m) if not isinstance(r,Exception) else {"state":"unavailable"} for f,m,r in zip(("M15","H1","H4"),(15,60,240),results)}
    dirs=[v.get("direction") for v in views.values() if v["state"]=="recent"]
    alignment=dirs[0] if len(dirs)==3 and len(set(dirs))==1 and dirs[0]!="flat" else "unconfirmed"
    m=views["M15"]
    scenarios={"above":m.get("window_high"),"below":m.get("window_low"),"range": "Wait for a completed close beyond a reference; a wick alone is not confirmation."}
    from app.services import native_learning_progress as lp
    try:
        report=await asyncio.to_thread(lp.report,"tickerall" if asset=="XAUUSD" else "marginpad")
        validation=report["validation"];v={k:validation.get(k) for k in ("state","outcomes","days","target_rate","wilson_lower","global_gate","regimes","loss_reasons","calibration_samples","brier")}
        latest=(report.get("history") or [{}])[0];learning={k:latest.get(k) for k in ("trained_through","trained_bars","updates","weights_changed","forward_state","forward_steps")}
    except Exception:v={"state":"unavailable","global_gate":False};learning={}
    objections=[]
    if len(dirs)!=3:objections.append("One or more timeframes lack recent completed data.")
    if alignment=="unconfirmed":objections.append("Three-timeframe directional alignment not confirmed.")
    if not v.get("global_gate"):objections.append("Prospective validation gate not passed.")
    return {"source":LABELS[asset],"asset":asset,"checked_at":now.isoformat(),"frames":views,"alignment":alignment,"scenarios":scenarios,"validation":v,"learning":learning,"objections":objections,"research_only":True,"execution":False}

def risk(equity,risk_pct,entry,stop,multiplier):
    values=(equity,risk_pct,entry,stop,multiplier)
    if not all(type(v) in (int,float) and isfinite(v) and 0<v<=1e12 for v in values) or risk_pct>100 or entry==stop:raise ValueError("Invalid risk inputs")
    budget=equity*risk_pct/100
    units=budget/(abs(entry-stop)*multiplier)
    if not isfinite(units) or units>1e12:raise ValueError("Invalid hypothetical units")
    return {"risk_budget":budget,"stop_distance":abs(entry-stop),"hypothetical_units":units,"multiplier":multiplier,"limitations":"User-specified currency per price unit, not verified broker lots; excludes fees, slippage, margin and gap risk."}

def format_desk(d):
    lines=[d["source"],"Completed-bar research · "+d["checked_at"],"Alignment: "+d["alignment"]]
    for f,v in d["frames"].items():
        lines.append(f+" · "+v["state"]+(" | close "+str(v["close"])+" | "+v["direction"]+" | "+v["as_of"] if "close" in v else ""))
    lines+=["Scenario boundaries (not targets): "+str(d["scenarios"]["above"])+" / "+str(d["scenarios"]["below"]),"Validation: "+str(d["validation"].get("state"))+" · outcomes "+str(d["validation"].get("outcomes","unknown")),"Counter-evidence: "+("; ".join(d["objections"]) or "No objection from these limited checks; not a validated trade."),"Research only. No live orders."]
    return "\n".join(lines)

async def paper_summary(asset):
    from app.services import gold_broker_paper as gp,marginpad_paper as np
    if asset=="XAUUSD" and not gold.configured():return {"state":"disabled"}
    if asset=="NAS100" and not mp.enabled():return {"state":"disabled"}
    report=await asyncio.to_thread(gp.report if asset=="XAUUSD" else np.report)
    state=report.get("state") if asset=="XAUUSD" else report.get("portfolio")
    if not isinstance(state,dict):state={}
    keys=("equity","peak_equity","balance","peak_balance","equity_known_usd","drawdown_pct","paused","wins","losses","closed","closed_costed","pending","net_known_usd","unknown","consecutive_losses","risk_fraction")
    # Keep virtual ledger aggregates only; journal separately limited.
    summary={k:v for k,v in state.items() if k in keys and (v is None or isinstance(v,(bool,int,float,str)))}
    if asset=="XAUUSD" and state.get("peak_equity") and state.get("equity") is not None:summary["current_drawdown_pct"]=100*(state["peak_equity"]-state["equity"])/state["peak_equity"]
    summary["active_virtual_position"]=bool(state.get("active")) if asset=="XAUUSD" else bool(state.get("pending"))
    summary["loss_reasons"]=state.get("loss_reasons",{})
    journal=[]
    for row in report.get("journal",[])[:5]:
        data=row.get("payload") or row.get("outcome") or {}
        journal.append({"date":row.get("event_at",row.get("frozen_at")),"kind":row.get("kind","pending" if row.get("outcome") is None else "evaluated"),"reason":data.get("reason",data.get("exit_reason")),"pnl":data.get("pnl",data.get("net_pnl_usd"))})
    return {"source":LABELS[asset],"paused":report.get("paused",state.get("paused")),"summary":summary,"recent_journal":journal,"research_only":True,"methodology":"Virtual ledger observations only; no actual broker fills or realized P&L."}


def management_scenario(entry,stop,target,observed,remaining_fraction=.5):
    """Hypothetical trade-management math, not a recommended stop movement."""
    vals=(entry,stop,target,observed,remaining_fraction)
    if not all(type(v) in (int,float) and isfinite(v) for v in vals) or min(entry,stop,target,observed)<=0 or not 0<remaining_fraction<1 or (stop-entry)*(target-entry)>=0:raise ValueError("Invalid simulated geometry")
    side=1 if target>entry else -1;r=abs(entry-stop);move=side*(observed-entry)/r;target_r=side*(target-entry)/r
    return {"observed_r":move,"target_r":target_r,"initial_stop_r":-1,"hypothetical_partial_r":(1-remaining_fraction)*move,"remaining_at_break_even_r":(1-remaining_fraction)*move,"remaining_at_initial_stop_r":(1-remaining_fraction)*move-remaining_fraction,"remaining_at_target_r":(1-remaining_fraction)*move+remaining_fraction*target_r,"research_only":True,"limitations":"Arithmetic scenario assuming fills at specified levels; excludes costs, slippage, gaps and execution. No stop is changed."}


async def specialist_summary(asset):
    """One native evidence pack, no extra LLM calls and no proxy/native pooling."""
    d=await desk(asset);m=d["frames"]["M15"];v=d["validation"]
    try:paper=await paper_summary(asset)
    except Exception:paper={"summary":{},"research_only":True}
    from app.services import research_desk_service as proxy
    try:
        row=(await proxy.get_desk("XAUUSD" if asset=="XAUUSD" else "NQ")).get("latest") or {}
        context={"source":"Separate daily spot Gold or QQQ proxy research, not native confirmation","observation_date":row.get("observation_date"),"bias":(row.get("report") or {}).get("bias")}
    except Exception:context={"state":"unavailable"}
    return {"source":d["source"],"checked_at":d["checked_at"],"specialists":[
      {"role":"Chief strategist","assessment":d["alignment"],"boundary":d["scenarios"]},
      {"role":"ICT analyst","assessment":m},
      {"role":"Macro context","assessment":context},
      {"role":"Quantitative analyst","assessment":v},
      {"role":"Risk manager","assessment":paper.get("summary",{})},
      {"role":"Execution research","assessment":"No native execution. Price boundary and simulated fill assumptions only."},
      {"role":"Learning supervisor","assessment":d["learning"]},
      {"role":"Devil's advocate","assessment":d["objections"]},
      {"role":"Data integrity","assessment":{f:{"state":x["state"],"as_of":x.get("as_of")} for f,x in d["frames"].items()}},
      {"role":"Journal mentor","assessment":"Use self-reported journal notes for reflection, never diagnose behavior from simulated losses alone."}
    ],"research_only":True,"methodology":"Deterministic specialist views, not separate autonomous AI agents."}
