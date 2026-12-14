"""Autonomous simulated lab. No TickerAll writes, no lots or broker fills."""
from datetime import timedelta
from hashlib import sha256
from math import isfinite
from copy import deepcopy
from app.database import get_supabase
from app.services import tickerall_service as feed
from app.services import gold_broker_learning as learning,gold_signal_validation as validation
START=10000.;FEE=.00025;RISK=.005;MAX_NOTIONAL=.1;DAILY_LOSS=.02;GAP=45
def initial():
    return {"equity":START,"peak_equity":START,"day":feed.now().date().isoformat(),"day_start_equity":START,"active":None,"last_setup":None,"wins":0,"losses":0,"unknown":0,"loss_reasons":{}}
def key():return {"dataset":feed.dataset(),"symbol":learning.symbol()}
def table(name):
    k=key()
    return get_supabase().table(name).select("*").eq("dataset",k["dataset"]).eq("symbol",k["symbol"])
def load_state(create=False):
    if not feed.configured() or not learning.symbol():return None
    rows=table("broker_paper_state").limit(1).execute().data
    if rows:return rows[0]
    if not create:return {"revision":0,"paused":True,"state":initial()}
    get_supabase().table("broker_paper_state").upsert({**key(),"state":initial(),"paused":True},on_conflict="dataset,symbol",ignore_duplicates=True).execute()
    return table("broker_paper_state").limit(1).execute().data[0]
def commit(row,state,paused,event=None):
    eid,kind,payload=event if event else (None,None,None)
    return get_supabase().rpc("commit_broker_paper",{"p_dataset":feed.dataset(),"p_symbol":learning.symbol(),"p_revision":row["revision"],
      "p_state":state,"p_paused":paused,"p_event_id":eid,"p_kind":kind,"p_payload":payload}).execute().data is True
def control(paused,revision):
    row=load_state(True)
    if not row or row["revision"]!=revision:return False
    return commit(row,row["state"],paused)
def rotate_validation(revision):
    row=load_state(False)
    if not row or row["revision"]!=revision or not row["paused"] or row["state"]["active"]:return False
    s=deepcopy(row["state"]);old=s.get("validation")
    if not old:return False
    retired=s.get("retired_validation_policies",[])
    if len(retired)>=64:return False
    s["retired_validation_policies"]=[*retired,old["policy_id"]]
    s["last_retired_validation"]=validation.evidence(old,feed.now())
    archive_validated_policy(s,old,feed.now())
    s.pop("validation",None)
    # Do not discard the current evidence unless a new screened cohort exists.
    if not validation.selected_policy(s):return False
    return commit(row,s,True)

def archive_validated_policy(state,stats,now):
    # Preserve separate policy-specific evidence, never transfer outcomes.
    if not validation.evidence(stats,now)["alert_eligible"]:return
    archive=[x for x in state.get("validated_policy_archive",[]) if x.get("policy_id")!=stats["policy_id"]]
    state["validated_policy_archive"]=[*archive,deepcopy(stats)][-4:]

def rollback_candidate(state,now):
    old=state.get("validation")
    if not old or state.get("active"):return None
    current=validation.evidence(old,now)
    # Do not interrupt an ordinary new cohort collecting its initial evidence.
    if current["state"]=="collecting_evidence" or current["alert_eligible"]:return None
    retired=state.get("retired_validation_policies",[])
    if len(retired)>=64:return None
    for stats in reversed(state.get("validated_policy_archive",[])):
        pid=stats.get("policy_id")
        if not pid or pid==old["policy_id"] or not validation.evidence(stats,now)["alert_eligible"]:continue
        trial=deepcopy(state)
        trial["validation"]=deepcopy(stats)
        trial["retired_validation_policies"]=[p for p in retired if p!=pid]+[old["policy_id"]]
        if not validation.selected_policy(trial):continue
        trial["validated_policy_archive"]=[x for x in trial["validated_policy_archive"] if x.get("policy_id")!=pid]
        trial["last_retired_validation"]=current
        trial["rollback"]={"from":old["policy_id"],"to":pid,"at":now.isoformat(),"state":"restored_paused","reason":current["drift_state"]}
        return trial
    return None

def risk_fraction(state,candidate):
    equity=state["equity"];peak=max(equity,state.get("peak_equity",START))
    if not isfinite(equity) or not isfinite(peak) or equity<=0:return 0.
    drawdown=1-equity/peak
    if drawdown>=.10-1e-9:return 0.
    fraction=RISK*(.5 if drawdown>=.05-1e-9 else 1.)
    if candidate.get("entry_regime")=="aligned_volatile":fraction*=.5
    return fraction

def setup_key(p):return sha256((learning.symbol()+"|"+p["confirmed_at"]).encode()).hexdigest()[:40]
def quote_valid(quote,now):
    try:
        return bool(quote and quote["fresh"] and 0<=(now-feed.parse(quote["timestamp"])).total_seconds()<=20 and 0<float(quote["bid"])<=float(quote["ask"]) and isfinite(float(quote["ask"])))
    except (KeyError,ValueError,TypeError,feed.FeedError):return False
def advance(state,paused,quote,candidate,now):
    s=deepcopy(state);day=now.date().isoformat()
    if s["day"]!=day and not s["active"]:s.update(day=day,day_start_equity=s["equity"])
    active=s["active"];ok=quote_valid(quote,now)
    if active:
        last=feed.parse(active["last_observed_at"])
        if (now-last).total_seconds()>GAP:
            event={**active,"reason":"quote_coverage_gap","closed_at":now.isoformat(),"pnl":None,"execution":"simulation_only"}
            s["active"]=None;s["unknown"]+=1
            if s.get("validation"):s["validation"]=validation.record(s["validation"],"coverage_unknown",event)
            return s,True,(active["id"]+":unknown","coverage_unknown",event)
        if not ok:return s,paused,None
        t=feed.parse(quote["timestamp"])
        if t<=last:return s,paused,None
        side=active["side"];exit_price=float(quote["bid"] if side==1 else quote["ask"])
        pnl=side*(exit_price-active["entry"])*active["units"]-FEE*(active["entry"]+exit_price)*active["units"]
        stop=side*(exit_price-active["stop"])<=0;target=side*(exit_price-active["target"])>=0
        day_stop=s["equity"]+pnl<=s["day_start_equity"]*(1-DAILY_LOSS)
        timed=(t-feed.parse(active["opened_at"])).total_seconds()>=3*3600
        reason="stop" if stop else "target" if target else "daily_loss_guard" if day_stop else "time_exit" if timed else "admin_pause" if paused else None
        if reason:
            if not isfinite(pnl):return s,True,None
            s["equity"]=round(s["equity"]+pnl,6);s["active"]=None
            s["peak_equity"]=max(s.get("peak_equity",START),s["equity"])
            s["wins"]+=int(pnl>0);s["losses"]+=int(pnl<=0)
            if pnl<=0:s["loss_reasons"][reason]=s["loss_reasons"].get(reason,0)+1
            event={**active,"exit":exit_price,"closed_at":t.isoformat(),"reason":reason,"pnl":round(pnl,6),"execution":"simulation_only"}
            if s.get("validation"):s["validation"]=validation.record(s["validation"],"closed",event)
            return s,paused or day_stop,(active["id"]+":closed","closed",event)
        active["last_observed_at"]=t.isoformat();active["mark_price"]=exit_price;active["unrealized_pnl"]=round(pnl,6)
        return s,paused,None
    if paused or not ok or not candidate or s["equity"]<=0 or s["equity"]<=s["day_start_equity"]*(1-DAILY_LOSS):return s,paused,None
    if now>=feed.parse(candidate["expires_at"]):return s,paused,None
    sid=setup_key(candidate)
    if sid==s["last_setup"]:return s,paused,None
    side=candidate["side"];entry=float(quote["ask"] if side==1 else quote["bid"]);stop=candidate["stop"];target=candidate["target"]
    # Revalidate both bid/ask at actual sampled virtual entry.
    bid=float(quote["bid"]);ask=float(quote["ask"])
    if (side==1 and not stop<bid<=ask<target) or (side==-1 and not target<bid<=ask<stop):return s,paused,None
    risk=abs(entry-stop)+FEE*(entry+stop);reward=side*(target-entry)-FEE*(entry+target)
    if risk<=0 or reward/risk<1.5 or ask-bid>min(abs(entry-stop)*.15,entry*.001):return s,paused,None
    net_rr=reward/risk
    if candidate.get("specialist_version"):
        # Preserve the entry-time model context after sampled quote revalidation.
        from app.services.gold_specialists import context
        before=candidate.get("specialist_context");after=context({**candidate,"net_rr":net_rr})
        if not before or before!=after:return s,paused,None
    fraction=risk_fraction(s,candidate)
    if fraction<=0:return s,True,None
    units=min(s["equity"]*fraction/risk,s["equity"]*MAX_NOTIONAL/entry)
    if not isfinite(units) or units<=0:return s,paused,None
    t=feed.parse(quote["timestamp"]).isoformat()
    active={"id":sid,"model":candidate["model"],"side":side,"entry":entry,"stop":stop,"target":target,"units":units,"risk_usd":risk*units,
       "opened_at":t,"last_observed_at":t,"mark_price":bid if side==1 else ask,"unrealized_pnl":-(ask-bid)*units-FEE*(bid+ask)*units,
       "execution":"simulation_only","confirmed_at":candidate["confirmed_at"],"net_rr":net_rr,"risk_fraction":fraction}
    policy_id=candidate.get("policy_id")
    if policy_id:
        stats=s.get("validation")
        if policy_id in s.get("retired_validation_policies",[]) or (stats and stats["policy_id"]!=policy_id):return s,paused,None
        if not stats:s["validation"]=validation.empty(policy_id)
        active["policy_id"]=policy_id
        if candidate.get("specialist_version"):
            for field in ("specialist_version","specialist_score","specialist_votes","specialist_context"):active[field]=candidate[field]
        if candidate.get("entry_regime"):active["entry_regime"]=candidate["entry_regime"]
        if candidate.get("feedback_evidence"):active["feedback_evidence"]=candidate["feedback_evidence"]
        evidence=validation.evidence(s["validation"],now)
        active["accuracy_gate"]=bool(evidence["alert_eligible"] and evidence["regimes"].get(candidate.get("entry_regime"),{}).get("eligible"))
    s["active"]=active;s["last_setup"]=sid
    return s,paused,(sid+":opened","opened",active)
def tick(quote,candidate):
    row=load_state(True)
    if not row:return None
    from app.config import get_settings
    if getattr(get_settings(),"tickerall_auto_policy_rollback_enabled",False):
        restored=rollback_candidate(row["state"],feed.now())
        if restored:
            commit(row,restored,True)
            return None
    if candidate and not candidate.get("policy_id"):candidate=None
    s,paused,event=advance(row["state"],row["paused"],quote,candidate,feed.now())
    if s!=row["state"] or paused!=row["paused"]:
        if not commit(row,s,paused,event):return None
        return event
    return None
def report():
    row=load_state(False)
    if not row:return {"paused":True,"state":initial(),"journal":[],"revision":0}
    journal=table("broker_paper_journal").order("event_at",desc=True).limit(40).execute().data
    from app.services import gold_practice_lane as practice
    try:
        practice_report=practice.report()
    except Exception as exc:
        practice_report={"state":"unavailable","error":type(exc).__name__,"real_orders":False,"alert_eligible":False}
    return {"paused":row["paused"],"state":row["state"],"revision":row["revision"],"practice":practice_report,
        "journal":[{k:v for k,v in r.items() if k not in ("dataset","symbol")} for r in journal],
        "validation":validation.evidence(row["state"].get("validation"),feed.now()),"last_retired_validation":row["state"].get("last_retired_validation"),
        "mode":"virtual USD account; units are hypothetical price units, not MT5 lots; no broker orders; sampled quotes may miss intraperiod touches; coverage gap pauses lab without invented P&L"}
