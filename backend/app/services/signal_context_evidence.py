"""Prospective regime evidence, never model confidence or a direction generator."""
from math import isfinite,sqrt
from datetime import timedelta
from app.services.tickerall_service import parse,FeedError
from app.services.regime_strategy import REGIMES

MIN=20
LOWER=.60
WINDOW=365

def empty():
    return {"n":0,"wins":0,"unknown":0,"net_r":0.0,"latest_at":None,"loss_reasons":{}}

def add(bucket,win,unknown,net_r,at,reason):
    out={**bucket,"loss_reasons":dict(bucket.get("loss_reasons",{}))}
    out["n"]+=1;out["wins"]+=int(win is True);out["unknown"]+=int(unknown is True)
    if type(net_r) in (int,float) and isfinite(net_r):out["net_r"]+=net_r
    if not win:
        key=reason if reason in ("stop","target","time_exit","daily_loss_guard","admin_pause","coverage_unknown","quote_coverage_gap","stop_or_ambiguous","ambiguous_or_invalidated","timeout","unfilled") else "other"
        out["loss_reasons"][key]=out["loss_reasons"].get(key,0)+1
    out["latest_at"]=at
    return out

def assess(bucket,now):
    b=bucket or empty()
    n=b["n"];w=b["wins"];u=b["unknown"]
    p=w/n if n else None;z=1.96
    lower=max(0,(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)) if n and 0<=w<=n else None
    try:fresh=bool(b["latest_at"] and timedelta(0)<=now-parse(b["latest_at"])<=timedelta(days=14))
    except (TypeError,ValueError,AttributeError,FeedError):fresh=False
    reasons=[]
    if n<MIN:reasons.append("insufficient_regime_evidence")
    if not fresh:reasons.append("stale_regime_evidence")
    if lower is None or lower<LOWER:reasons.append("regime_lower_bound")
    if n and (u/n>.05 or b["net_r"]<=0):reasons.append("weak_regime_outcomes")
    return {**b,"target_rate":p,"wilson_lower":lower,"minimum":MIN,"required_lower":LOWER,"eligible":not reasons,"reasons":reasons}

def gold_record(stats,event,win,known,pnl,risk):
    name=event.get("entry_regime")
    if name not in REGIMES:return stats
    buckets=dict(stats.get("regime_evidence",{}))
    buckets[name]=add(buckets.get(name,empty()),win,not known,pnl/risk if known else None,event["closed_at"],event.get("reason"))
    return {**stats,"regime_evidence":buckets}

def nasdaq_buckets(rows,now):
    out={name:empty() for name in REGIMES}
    valid=[]
    for row in rows:
        try:
            frozen=parse(row["frozen_at"]);evaluated=parse(row["evaluated_at"])
            if not now-timedelta(days=WINDOW)<=frozen<=evaluated<now:continue
            name=row["artifact"]["signal"].get("entry_regime")
            f=row["forward"]
            if name not in REGIMES or not f:continue
            valid.append((evaluated,name,f))
        except (KeyError,TypeError,ValueError,AttributeError,FeedError):continue
    for evaluated,name,f in sorted(valid,key=lambda item:item[0]):
        out[name]=add(out[name],f.get("target_win") is True,f.get("unknown") is True,f.get("net_r"),evaluated.isoformat(),f.get("reason"))
    return out

def report(buckets,now):
    return {name:assess((buckets or {}).get(name),now) for name in REGIMES}
