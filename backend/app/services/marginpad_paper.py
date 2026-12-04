"""Independent NAS100 paper lab and research radar; no broker execution.

Paper attempts are model-specific, prospectively frozen and never pooled into
the signal-validation ledger. Unknown coverage pauses new exposure.
"""
import asyncio
from datetime import timedelta
from math import isfinite
from collections import defaultdict
from statistics import mean
from app.database import get_supabase
from app.services import marginpad_service as mp,marginpad_learning as learning,marginpad_validation as validation
from app.services.nasdaq_policy_ledger import outcome,COST
from app.services.tickerall_service import parse

VERSION="marginpad-nas100-paper-v1"
START=10000.
RISK=.005
NOTIONAL=.10
LOCK=asyncio.Lock()

def rows(fields="*"):
    return mp.scoped("broker_learning_cohorts",fields).eq("version",VERSION)
def history():
    return rows().order("frozen_at",desc=True).limit(366).execute().data

def ledger(records):
    capital=START;peak=START;dd=0.;known=[];unknown=0;pending=0;reasons={};sessions=defaultdict(list)
    for row in sorted(records,key=lambda r:r["frozen_at"]):
        f=row.get("forward")
        if f is None:pending+=1;continue
        reason=f["reason"];reasons[reason]=reasons.get(reason,0)+1
        if f.get("unknown"):unknown+=1;continue
        if f.get("net_r") is None:continue
        pnl=float(f["net_r"])*float(row["artifact"]["planned_risk_usd"])
        capital+=pnl;known.append(pnl);peak=max(capital,peak);dd=max(dd,(peak-capital)/peak)
        sessions[str(parse(row["frozen_at"]).hour//4*4).zfill(2)+":00 UTC"].append(pnl)
    return {"equity_known_usd":round(capital,2),"starting_cash":START,"closed_costed":len(known),"pending":pending,"unknown":unknown,"drawdown_pct":100*dd,"wins":sum(x>0 for x in known),"losses":sum(x<0 for x in known),"net_known_usd":round(capital-START,2),"paused":bool(unknown or capital<=0 or dd>=.10),"loss_reasons":reasons,"sessions":[{"utc_block":k,"closed":len(v),"mean_net_usd":mean(v)} for k,v in sorted(sessions.items())],"known_pnl":known}

def risk_budget(portfolio,signal):
    # Conservative de-risking only: never exceed the original risk cap.
    drawdown=float(portfolio.get("drawdown_pct",0))
    if not isfinite(drawdown) or drawdown<0 or drawdown>=10 or portfolio.get("paused"):return 0.
    risk=RISK*.5 if drawdown>=5 else RISK*.75 if drawdown>=2.5 else RISK
    if signal.get("volatility_regime")=="high":risk*=.5
    return risk

def size(signal,equity,risk_fraction=RISK):
    entry=float(signal["entry_limit"]);stop=float(signal["stop"]);risk=abs(entry-stop)+COST*entry
    if not all(isfinite(x) and x>0 for x in (entry,stop,risk,equity,risk_fraction)) or risk_fraction>RISK:return None
    units=min(equity*risk_fraction/risk,equity*NOTIONAL/entry)
    return {"units":units,"planned_risk_usd":units*risk,"notional_usd":units*entry,"risk_fraction":risk_fraction}

def model():
    r=learning.cohorts("id,artifact,forward").limit(1).execute().data
    return r[0] if r else None

def radar():
    if not mp.enabled():return {"state":"disabled","candidate":None}
    m=model()
    if not m:return {"state":"awaiting_model","candidate":None}
    now=mp.now();frames={f:mp.rows(f,n) for f,n in (("M15",200),("H1",80),("H4",40))}
    signal=validation.candidate(frames,m["artifact"],now)
    if signal:
        d=learning.features(frames);state=d[2][-1]
        signal={**signal,"volatility_regime":"high" if state and state[-1] else "normal" if state else "unknown"}
    return {"state":"research_candidate" if signal else "no_fresh_setup","candidate":signal,"model_id":m["id"],"forward_state":(m.get("forward") or {}).get("status","collecting"),"execution":False,"outbound":False}

def report():
    if not mp.enabled():return {"state":"disabled","journal":[]}
    data=history();v=ledger(data);known=v.pop("known_pnl")
    # Bootstrap only observed modeled outcomes, no fabricated trades.
    if len(known)>=20:
        import numpy as np
        rng=np.random.default_rng(17);sample=rng.choice(known,size=(500,min(50,len(known))),replace=True)
        terminal=v["equity_known_usd"]+sample.sum(axis=1)
        v["robustness"]={"paths":500,"p05_usd":float(np.percentile(terminal,5)),"median_usd":float(np.median(terminal)),"method":"Resampled simulated trade P&L; not a forecast"}
    else:v["robustness"]={"state":"insufficient_completed_trades","minimum":20}
    return {"state":"paused" if v["paused"] else "research_only","portfolio":v,"journal":[{"frozen_at":r["frozen_at"],"model_id":r["artifact"]["model_id"],"signal":r["artifact"]["signal"],"planned_risk_usd":r["artifact"]["planned_risk_usd"],"outcome":r["forward"]} for r in data[:20]],"methodology":"One daily hypothetical setup at most, conservative entry/stop/target observations; At most 0.5% planned risk and 10% notional cap; lower risk at drawdown and high observed volatility, gap risk may exceed planned risk. Unknown coverage halts further entries. No broker fills or orders."}

async def refresh():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            db=get_supabase();now=mp.now();data=await asyncio.to_thread(history)
            pending=[r for r in data if r["forward"] is None]
            if pending:
                r=pending[-1];bars=await asyncio.to_thread(mp.rows,"M15",120,(parse(r["frozen_at"])-timedelta(microseconds=1)).isoformat(),True)
                f=outcome(r["artifact"]["signal"],r["frozen_at"],[{**b,"bar_start":b["datetime"]} for b in bars],now)
                if f is None:return {"state":"pending","asset_errors":{}}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").update({"forward":f,"evaluated_at":now.isoformat()}).eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",VERSION).eq("id",r["id"]).is_("evaluated_at","null").execute())
                return {"state":"resolved","asset_errors":{}}
            v=ledger(data)
            if v["paused"]:return {"state":"risk_paused","asset_errors":{}}
            if len(data)>=365:return {"state":"journal_limit_review_required","asset_errors":{}}
            if any(r["observation_date"]==now.date().isoformat() for r in data):return {"state":"daily_attempt_already_recorded","asset_errors":{}}
            scan=await asyncio.to_thread(radar)
            if not scan.get("candidate"):return {"state":scan["state"],"asset_errors":{}}
            sizing=size(scan["candidate"],v["equity_known_usd"],risk_budget(v,scan["candidate"]))
            if not sizing:return {"state":"invalid_risk","asset_errors":{}}
            await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":now.date().isoformat(),"frozen_at":mp.now().isoformat(),"artifact":{"signal":scan["candidate"],"model_id":scan["model_id"],"risk_policy":"drawdown-volatility-cap-v1",**sizing},"historical":{"research_only":True}},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            return {"state":"paper_attempt_recorded","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_paper":type(exc).__name__}}
