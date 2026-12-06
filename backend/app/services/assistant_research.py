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
    found={}
    for b in rows:
        try:
            t=gold.parse(b["datetime"]);o,h,l,c=(float(b[k]) for k in ("open","high","low","close"))
            if t+timedelta(minutes=minutes)>now or not all(isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:continue
            row={"datetime":t.isoformat(),"open":o,"high":h,"low":l,"close":c}
            if t in found and found[t]!=row:found[t]=None
            else:found[t]=row
        except (KeyError,TypeError,ValueError,AttributeError,gold.FeedError):continue
    return [v for _,v in sorted(found.items()) if v is not None]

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
    keys=("balance","peak_balance","equity_known_usd","drawdown_pct","paused","active","position","wins","losses","closed","unknown","consecutive_losses","risk_fraction")
    # Keep virtual ledger aggregates only; journal separately limited.
    summary={k:v for k,v in state.items() if k in keys and (v is None or isinstance(v,(bool,int,float,str)))}
    journal=[]
    for row in report.get("journal",[])[:5]:
        data=row.get("payload") or row.get("outcome") or {}
        journal.append({"date":row.get("event_at",row.get("frozen_at")),"kind":row.get("kind","pending" if row.get("outcome") is None else "evaluated"),"reason":data.get("reason",data.get("exit_reason")),"pnl":data.get("pnl",data.get("net_pnl_usd"))})
    return {"source":LABELS[asset],"paused":report.get("paused",state.get("paused")),"summary":summary,"recent_journal":journal,"research_only":True,"methodology":"Virtual ledger observations only; no actual broker fills or realized P&L."}
