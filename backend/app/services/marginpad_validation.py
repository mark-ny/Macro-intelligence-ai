"""Prospective NAS100 policy-specific simulated outcome ledger. No alerts/orders."""
import asyncio
from datetime import timedelta
from math import isfinite
import numpy as np
from app.config import get_settings
from app.database import get_supabase
from app.services import marginpad_service as mp,marginpad_learning as learning,gold_broker_learning as engine
from app.services.intraday_learning_service import action,SHAPE
from app.services.tickerall_service import parse
from app.services.nasdaq_policy_ledger import outcome,evidence
from app.services import marginpad_calibration as calibration,contextual_forecast
from app.services.continuous_learning_service import digest
LOCK=asyncio.Lock()
PREFIX="marginpad-nas100-attempt-v1:"
def attempts(fields="*"):
    return mp.scoped("broker_learning_cohorts",fields).like("version",PREFIX+"%")
def pinned():
    from app.services import nasdaq_policy_governance as governance
    # A committed control pointer remains authoritative even if automation is disabled.
    if mp.enabled():
        row=governance.control()
        if row:
            active=row["artifact"].get("active")
            if not isinstance(active,str) or not active.startswith(PREFIX):raise ValueError("Invalid policy control")
            return active
    # Keep the first selected forward-screened policy pinned; never pool models.
    old=attempts("version").order("frozen_at").limit(1).execute().data
    if old:return old[0]["version"]
    rows=learning.cohorts("id,artifact,forward").limit(8).execute().data
    for r in rows:
        if (r.get("forward") or {}).get("status")=="review_required" and r["artifact"].get("rule"):
            return PREFIX+str(r["id"])
    return None
def deterioration(rows,now):
    """Fixed-policy forward monitoring, not a calibrated probability model."""
    data=sorted((r for r in rows if r.get("forward") and now-timedelta(days=365)<=parse(r["frozen_at"])<=now),key=lambda r:parse(r["frozen_at"]))
    recent=data[-30:];n=len(recent)
    wins=sum(r["forward"].get("target_win") is True for r in recent)
    unknown=sum(r["forward"].get("unknown") is True for r in recent)
    net=0.;peak=0.;drawdown=0.;invalid=0;reasons={}
    for row in recent:
        f=row["forward"];reason=f.get("reason","unclassified");reasons[reason]=reasons.get(reason,0)+1
        value=f.get("net_r")
        if value is not None:
            if type(value) not in (float,int) or not isfinite(value):invalid+=1;continue
            net+=value;peak=max(peak,net);drawdown=max(drawdown,peak-net)
    stale=not recent or now-parse(recent[-1]["frozen_at"])>timedelta(days=14)
    failures=[]
    if n<30:failures.append("insufficient_recent_attempts")
    if stale:failures.append("stale_evidence")
    if n==30 and wins<24:failures.append("recent_target_rate_below_gate")
    if unknown>1:failures.append("unknown_coverage")
    if n==30 and net<=0:failures.append("nonpositive_recent_net_r")
    if drawdown>=10:failures.append("recent_drawdown_limit")
    if invalid:failures.append("invalid_outcome")
    return {"state":"suspended" if failures else "stable","alert_allowed":not failures,"reasons":failures,
            "recent_attempts":n,"recent_target_rate":wins/n if n else None,"recent_unknown":unknown,
            "recent_net_r":net,"recent_drawdown_r":drawdown,"recent_loss_reasons":reasons,
            "latest_attempt_at":recent[-1]["frozen_at"] if recent else None,
            "calibration_state":"not_available_no_frozen_probability","automatic_promotion":False}

def report(version_override=None):
    if not mp.enabled():return {"state":"disabled","attempts":0,"eligible":False,"outbound":False}
    version=version_override or pinned()
    if not version:return {"state":"awaiting_forward_screened_model","attempts":0,"eligible":False,"outbound":False}
    rows=attempts("frozen_at,evaluated_at,artifact,forward").eq("version",version).order("frozen_at",desc=True).limit(366).execute().data
    recent=rows[:10]
    now=mp.now();valid_rows=[r for r in rows if parse(r["frozen_at"])<=now]
    metrics=evidence(valid_rows,now);monitor=deterioration(valid_rows,now)
    calibrated=calibration.evaluate(valid_rows,now);monitor["calibration_state"]=calibrated["state"]
    from app.services import signal_context_evidence as context
    regimes=context.report(context.nasdaq_buckets(valid_rows,now),now)
    metrics["eligible"]=bool(metrics["eligible"] and monitor["alert_allowed"])
    if not monitor["alert_allowed"]:metrics["state"]="suspended_or_collecting"
    return {**metrics,"regimes":regimes,"monitor":monitor,"calibration":calibrated,"contextual_calibration":contextual_forecast.evaluate(valid_rows,now),"policy":version,"pending":sum(r["forward"] is None for r in rows),"outbound":bool(get_settings().marginpad_validated_alerts_enabled and metrics["eligible"]),"recent":[{"frozen_at":r["frozen_at"],"signal":r["artifact"]["signal"],"outcome":r["forward"]} for r in recent]}

def candidate(frames,artifact,now):
    from app.services import broker_session_calendar as calendar
    if calendar.status(mp.symbol(),now,"marginpad")["state"] in ("reviewed_closed","review_required"):return None
    bars=frames["M15"]
    if not bars:return None
    last=parse(bars[-1]["datetime"])+timedelta(minutes=15)
    if not timedelta(0)<=now-last<=timedelta(minutes=30):return None
    d=learning.features(frames);q=np.asarray(artifact["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():return None
    vote=action(q,d[2][-1],0,d[3][-1]);rule=artifact.get("rule")
    if not vote or not rule:return None
    event=next((x for x in engine.event_map(bars[-96:],d[3][-96:]).get(min(len(bars),96)-1,[]) if x["model"]==rule["model"] and x["side"]==vote),None)
    if not event:return None
    entry=bars[-1]["close"];ref=event["entry"];risk=abs(ref-event["stop"])*rule["stop_factor"]
    stop=ref-vote*risk;target=ref+vote*risk*rule["target_r"]
    if risk<=0 or vote*(target-event["target"])>0 or vote*(entry-stop)<=0 or vote*(target-entry)<=0:return None
    limit=(target+1.5*stop)/2.5
    if vote*(limit-entry)<0:return None
    from app.services.regime_strategy import regime
    return {"entry_regime":regime(d[2][-1],d[3][-1]),"direction":"long" if vote==1 else "short","entry":entry,"entry_limit":limit,"stop":stop,"targets":[{"price":target}],"expires_at":(last+timedelta(minutes=45)).isoformat(),"instrument":"MarginPad NAS100 index reference","model":rule["model"],"quote_at":last.isoformat()}

async def _refresh(version_override=None,shadow=False):
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            version=version_override or await asyncio.to_thread(pinned)
            if not version:return {"state":"awaiting_forward_screened_model","asset_errors":{}}
            db=get_supabase();now=mp.now()
            pending=await asyncio.to_thread(lambda:attempts().eq("version",version).is_("evaluated_at","null").order("frozen_at").limit(1).execute().data)
            if pending:
                row=pending[0];bars=await asyncio.to_thread(mp.rows,"M15",120,(parse(row["frozen_at"])-timedelta(microseconds=1)).isoformat(),True)
                result=outcome(row["artifact"]["signal"],row["frozen_at"],[{**b,"bar_start":b["datetime"]} for b in bars],now)
                if result is None:return {"state":"pending","asset_errors":{}}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").update({"forward":result,"evaluated_at":now.isoformat()}).eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",version).eq("id",row["id"]).is_("evaluated_at","null").execute())
                return {"state":"resolved","asset_errors":{}}
            model=await asyncio.to_thread(lambda:learning.cohorts("artifact,historical").eq("id",version[len(PREFIX):]).limit(1).execute().data)
            if not model:return {"state":"model_missing","asset_errors":{}}
            artifact=model[0]["artifact"];audit=(model[0].get("historical") or {}).get("learning_audit",{})
            raw=artifact.get("q")
            if raw is None or audit.get("incumbent_weight_hash")!=digest(raw):
                return {"state":"model_integrity_failed","asset_errors":{"marginpad_validation":"ModelIntegrityMismatch"}}
            frames=await asyncio.to_thread(learning.load);now=mp.now()
            signal=await asyncio.to_thread(candidate,frames,model[0]["artifact"],now)
            if not signal:return {"state":"no_fresh_model_setup","asset_errors":{}}
            prior=await asyncio.to_thread(report,version)
            past=await asyncio.to_thread(lambda:attempts("frozen_at,evaluated_at,artifact,forward").eq("version",version).order("frozen_at",desc=True).limit(366).execute().data)
            prediction=calibration.forecast(past,now)
            contextual=contextual_forecast.forecast(past,signal,now)
            saved=await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":version,"observation_date":now.date().isoformat(),"frozen_at":now.isoformat(),"artifact":{"signal":signal,"probability_forecast":prediction,"contextual_forecast":contextual},"historical":{"research_only":True}},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            if saved.data and not shadow and prior["eligible"] and get_settings().marginpad_validated_alerts_enabled:
                from app.services.marginpad_alerts import notify
                notification=await notify(version,signal,prior)
                return {"state":"recorded","notification":notification,"asset_errors":notification.get("asset_errors",{})}
            return {"state":"recorded_or_already_claimed","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_validation":type(exc).__name__}}

async def refresh():
    result=await _refresh()
    from app.services import nasdaq_policy_governance as governance
    if not mp.enabled() or not governance.enabled() or result.get("asset_errors"):return result
    try:
        row=await asyncio.to_thread(governance.control)
        active=await asyncio.to_thread(pinned)
        if not active:return result
        current=await asyncio.to_thread(report,active)
        # Do not start a competing first ledger before the incumbent is pinned.
        if not current.get("attempts",0) and not current.get("pending",0):return result
        artifact=(row or {}).get("artifact",{})
        challenger=await asyncio.to_thread(governance.shadow,active,artifact.get("retired",[]))
        previous=artifact.get("previous")
        if challenger:
            shadow_result=await _refresh(challenger,shadow=True)
            result["shadow_research"]=shadow_result
            if shadow_result.get("asset_errors"):
                result["asset_errors"].update(shadow_result["asset_errors"]);return result
        cr=await asyncio.to_thread(report,challenger) if challenger else {}
        pr=await asyncio.to_thread(report,previous) if previous else {}
        choice=governance.choose(active,challenger,previous,current,cr,pr)
        if choice:
            new,reason=choice
            if await asyncio.to_thread(governance.commit,row,active,new,reason,mp.now()):
                result["governance"]={"state":reason,"active":new,"previous":active}
        return result
    except Exception as exc:
        result.setdefault("asset_errors",{})["marginpad_governance"]=type(exc).__name__
        return result
