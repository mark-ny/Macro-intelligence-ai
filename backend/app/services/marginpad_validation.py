"""Prospective NAS100 policy-specific simulated outcome ledger. No alerts/orders."""
import asyncio
from datetime import timedelta
import numpy as np
from app.config import get_settings
from app.database import get_supabase
from app.services import marginpad_service as mp,marginpad_learning as learning,gold_broker_learning as engine
from app.services.intraday_learning_service import action,SHAPE
from app.services.tickerall_service import parse
from app.services.nasdaq_policy_ledger import outcome,evidence
LOCK=asyncio.Lock()
PREFIX="marginpad-nas100-attempt-v1:"
def attempts(fields="*"):
    return mp.scoped("broker_learning_cohorts",fields).like("version",PREFIX+"%")
def pinned():
    # Keep the first selected forward-screened policy pinned; never pool models.
    old=attempts("version").order("frozen_at").limit(1).execute().data
    if old:return old[0]["version"]
    rows=learning.cohorts("id,artifact,forward").limit(8).execute().data
    for r in rows:
        if (r.get("forward") or {}).get("status")=="review_required" and r["artifact"].get("rule"):
            return PREFIX+str(r["id"])
    return None
def report():
    if not mp.enabled():return {"state":"disabled","attempts":0,"eligible":False,"outbound":False}
    version=pinned()
    if not version:return {"state":"awaiting_forward_screened_model","attempts":0,"eligible":False,"outbound":False}
    rows=attempts("frozen_at,forward").eq("version",version).order("frozen_at",desc=True).limit(366).execute().data
    recent=attempts("frozen_at,artifact,forward").eq("version",version).order("frozen_at",desc=True).limit(10).execute().data
    metrics=evidence(rows,mp.now())
    return {**metrics,"policy":version,"pending":sum(r["forward"] is None for r in rows),"outbound":bool(get_settings().marginpad_validated_alerts_enabled and metrics["eligible"]),"recent":[{"frozen_at":r["frozen_at"],"signal":r["artifact"]["signal"],"outcome":r["forward"]} for r in recent]}

def candidate(frames,artifact,now):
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
    return {"direction":"long" if vote==1 else "short","entry":entry,"entry_limit":limit,"stop":stop,"targets":[{"price":target}],"expires_at":(last+timedelta(minutes=45)).isoformat(),"instrument":"MarginPad NAS100 index reference","model":rule["model"],"quote_at":last.isoformat()}

async def refresh():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            version=await asyncio.to_thread(pinned)
            if not version:return {"state":"awaiting_forward_screened_model","asset_errors":{}}
            db=get_supabase();now=mp.now()
            pending=await asyncio.to_thread(lambda:attempts().eq("version",version).is_("evaluated_at","null").order("frozen_at").limit(1).execute().data)
            if pending:
                row=pending[0];bars=await asyncio.to_thread(mp.rows,"M15",120,(parse(row["frozen_at"])-timedelta(microseconds=1)).isoformat(),True)
                result=outcome(row["artifact"]["signal"],row["frozen_at"],[{**b,"bar_start":b["datetime"]} for b in bars],now)
                if result is None:return {"state":"pending","asset_errors":{}}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").update({"forward":result,"evaluated_at":now.isoformat()}).eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",version).eq("id",row["id"]).is_("evaluated_at","null").execute())
                return {"state":"resolved","asset_errors":{}}
            model=await asyncio.to_thread(lambda:learning.cohorts("artifact").eq("id",version[len(PREFIX):]).limit(1).execute().data)
            if not model:return {"state":"model_missing","asset_errors":{}}
            frames=await asyncio.to_thread(learning.load);now=mp.now()
            signal=await asyncio.to_thread(candidate,frames,model[0]["artifact"],now)
            if not signal:return {"state":"no_fresh_model_setup","asset_errors":{}}
            prior=await asyncio.to_thread(report)
            saved=await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":version,"observation_date":now.date().isoformat(),"frozen_at":now.isoformat(),"artifact":{"signal":signal},"historical":{"research_only":True}},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            if saved.data and prior["eligible"] and get_settings().marginpad_validated_alerts_enabled:
                from app.services.marginpad_alerts import notify
                notification=await notify(version,signal,prior)
                return {"state":"recorded","notification":notification,"asset_errors":notification.get("asset_errors",{})}
            return {"state":"recorded_or_already_claimed","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_validation":type(exc).__name__}}
