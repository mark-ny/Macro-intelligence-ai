"""Manually reviewed research-only selection, immutable review history.
An approved shadow artifact cannot send alerts or modify production weights.
"""
from datetime import datetime,timezone,timedelta
from uuid import UUID
import numpy as np
from app.database import get_supabase
from app.cache import ttl_cache,clear_cache
from app.services.intraday_learning_service import VERSION,SHAPE,features,action
from app.services.intraday_models_service import load_intraday
from app.services.advanced_ict_service import utc_time,INTERVAL

def eligible(cohort):
    f=cohort.get("forward") or {}
    a=f.get("candidate_mean_pct");b=f.get("baseline_mean_pct")
    return bool(cohort.get("version")==VERSION and f.get("status")=="review_required" and f.get("valid_steps",0)>=100 and f.get("gap_exposure_steps") == 0 and f.get("exposed_steps",0)>=30 and a is not None and b is not None and a>max(b,0)
        and f.get("candidate_drawdown_pct",float("inf"))<=f.get("baseline_drawdown_pct",-1))

def latest_review(db,asset):
    rows=db.table("shadow_model_reviews").select("*").eq("asset",asset).order("revision",desc=True).limit(1).execute().data
    return rows[0] if rows else None

def review(asset,operation,cohort_id,note,expected_revision):
    db=get_supabase();last=latest_review(db,asset);revision=last["revision"] if last else 0
    if expected_revision!=revision:raise ValueError("Review state changed; reload before retrying")
    current=last["cohort_id"] if last else None
    if operation=="select":
        rows=db.table("price_learning_cohorts").select("id,asset,version,forward").eq("asset",asset).eq("id",str(UUID(str(cohort_id)))).limit(1).execute().data
        if not rows or not eligible(rows[0]):raise ValueError("Independent prospective evidence gate not met")
        selected=rows[0]["id"]
        if selected==current:raise ValueError("Already selected")
    elif operation=="rollback":
        if not last:raise ValueError("No review to roll back")
        selected=last["previous_cohort_id"]
        if selected==current:raise ValueError("No previous selection")
    else:raise ValueError("Unknown operation")
    result=db.table("shadow_model_reviews").insert({"asset":asset,"revision":revision+1,"operation":operation,"cohort_id":selected,"previous_cohort_id":current,"note":note.strip()}).execute()
    clear_cache()
    return {"status":"review_recorded","selection":result.data[0],"production_changed":False}

@ttl_cache(seconds=60)
async def shadow_status(asset):
    db=get_supabase();last=latest_review(db,asset)
    rows=db.table("price_learning_cohorts").select("id,asset,version,observation_date,forward").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(20).execute().data
    candidates=[{"id":r["id"],"observation_date":r["observation_date"],"eligible":eligible(r),"forward":r["forward"]} for r in rows]
    output=None
    if last and last["cohort_id"]:
        models=db.table("price_learning_cohorts").select("artifact").eq("asset",asset).eq("id",last["cohort_id"]).limit(1).execute().data
        if models:
            artifact=models[0]["artifact"];q=np.asarray(artifact["q"])
            bars=await load_intraday(asset,480)
            now=datetime.now(timezone.utc)
            if bars and now-(utc_time(bars[-1]["datetime"])+INTERVAL)<=timedelta(minutes=30) and q.shape==SHAPE and np.isfinite(q).all():
                _,_,states,gates=features(bars)
                if states[-1] is not None:
                    vote=action(q,states[-1],0,gates[-1])
                    output={"direction":{-1:"short",0:"neutral",1:"long"}[vote],"as_of":(utc_time(bars[-1]["datetime"])+INTERVAL).isoformat(),"methodology":"Hypothetical from-flat shadow action; not sequential forward P&L or production signal."}
    return {"asset":asset,"revision":last["revision"] if last else 0,"selected_cohort":last["cohort_id"] if last else None,
        "previous_cohort":last["previous_cohort_id"] if last else None,"candidates":candidates,"shadow_output":output,
        "production_changed":False,"automatic_promotion":False}
