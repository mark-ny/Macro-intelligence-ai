"""Causal derivatives-context sequential challenger; no promotion or signal changes."""
import asyncio
from datetime import timedelta
from bisect import bisect_right
import numpy as np
from app.database import get_supabase
from app.services import marginpad_service as mp,marginpad_learning as native,gold_broker_learning as engine,marginpad_derivatives as derivatives,marginpad_context_learning as context
from app.services.tickerall_service import parse
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE

VERSION="marginpad-nas100-context-sequential-v1"
C_SHAPE=(4,)+SHAPE
MIN_DAYS=30
def snapshots():
    return mp.scoped("broker_learning_cohorts","frozen_at,artifact").eq("version",derivatives.VERSION).order("frozen_at",desc=True).limit(180).execute().data

def features(frames,rows):
    prices,stamps,states,gates=native.features(frames)
    times=[];codes=[];previous=None;prev_time=None
    for r in sorted(rows,key=lambda r:parse(r["frozen_at"])):
        t=parse(r["frozen_at"]);snap=r["artifact"]["snapshots"]
        # Each input must actually have been observed by the frozen timestamp.
        safe={k:v for k,v in snap.items() if v.get("state")=="observed" and v.get("as_of") and parse(v["as_of"])<=t}
        c=context.contexts(safe,previous if prev_time and t-prev_time<=timedelta(days=3) else None)
        previous=safe;prev_time=t
        if not c:continue
        # Descriptive risk-context bins, no assumption of a directional edge.
        votes=[1 if c.get(k)==v else -1 if c.get(k)==w else 0 for k,v,w in (("positioning","long_crowded","short_crowded"),("liquidation","short_flush","long_flush"),("funding","positive","negative"),("estimated_cluster_skew","short_heavy","long_heavy"),("open_interest","expanding","contracting")) if k in c]
        code=1 if sum(votes)<0 else 3 if sum(votes)>0 else 2
        times.append(t);codes.append(code)
    used=set();out=[]
    for stamp,state in zip(stamps,states):
        j=bisect_right(times,stamp+timedelta(minutes=15))-1
        code=codes[j] if j>=0 and stamp+timedelta(minutes=15)-times[j]<=timedelta(hours=6) else 0
        if state is not None and code:used.add(times[j].date())
        out.append((code,)+state if state is not None else None)
    return (prices,stamps,out,gates),len(used)

def compare(frames,rows,artifact,start,end):
    base=native.features(frames);d,days=features(frames,rows);bars=frames["M15"]
    q=np.asarray(artifact["q"]);bq=np.asarray(artifact["baseline_q"])
    if q.shape!=C_SHAPE or bq.shape!=SHAPE or not np.isfinite(q).all() or not np.isfinite(bq).all():raise ValueError("InvalidContextPolicy")
    primary=engine.evaluate(base,bars,bq,start,end)
    result=engine.challenger_comparison(d,bars,q,primary,start,end,artifact["training"])
    context_steps=sum(s is not None and s[0]!=0 for s in d[2][start:end-1])
    result.update({"context_steps":context_steps,"matched_days_all_context":days,"baseline_policy_mean_pct":primary["candidate_mean_pct"],"status":"review_required" if context_steps>=60 and result["comparison"]=="review_only" else "no_demonstrated_edge","automatic_promotion":False})
    return result

def train(frames,rows):
    d,days=features(frames,rows);bars=frames["M15"];cut=int(len(bars)*.7)
    train_days={d[1][i].date() for i,s in enumerate(d[2][:cut]) if s is not None and s[0]!=0}
    count=sum(s is not None and s[0]!=0 for s in d[2][:cut])
    if len(train_days)<MIN_DAYS or count<200:return None,{"state":"collecting_context","matched_days":days,"development_days":len(train_days),"development_context_steps":count,"minimum_days":MIN_DAYS}
    q,meta=engine.replay_fit(d,bars,cut,shape=C_SHAPE,prioritized=True)
    base=native.features(frames);bq,_=engine.replay_fit(base,bars,cut,prioritized=True)
    artifact={"q":q.tolist(),"baseline_q":bq.tolist(),"training":meta,"context":{f:frames[f][-n:] for f,n in (("M15",480),("H1",160),("H4",80))},"trained_through":bars[-1]["datetime"],"training_hash":digest({"frames":frames,"snapshots":rows,"cut":cut})}
    # Freeze development-only weights; historical holdout is not reused for fitting.
    metrics=compare(frames,rows,artifact,cut,len(bars))
    metrics.update(state="frozen",training_days=len(train_days),training_context_steps=count,holdout_start=bars[cut]["datetime"],weight_hash=digest(artifact["q"]))
    return artifact,metrics

def query(fields="*"):return mp.scoped("broker_learning_cohorts",fields).eq("version",VERSION).order("frozen_at",desc=True)
def report():
    if not mp.enabled():return {"state":"disabled"}
    r=query("frozen_at,historical,forward").limit(1).execute().data
    if r:return {"state":"frozen","cohort":r[0],"automatic_promotion":False}
    return {"state":"collecting_context","snapshot_count":len(snapshots()),"minimum_development_days":MIN_DAYS,"automatic_promotion":False}
async def refresh():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    async with engine.LOCK:
        try:
            rows=await asyncio.to_thread(snapshots)
            if len(rows)<MIN_DAYS:return {"state":"collecting_context","snapshot_count":len(rows),"asset_errors":{}}
            existing=await asyncio.to_thread(lambda:query().limit(1).execute().data)
            if existing:
                r=existing[0]
                if r["forward"] is not None:return {"state":"evaluated_review_required","asset_errors":{}}
                art=r["artifact"];frames={f:ctx+await asyncio.to_thread(mp.rows,f,1200,ctx[-1]["datetime"],True) for f,ctx in art["context"].items()}
                start=next((i for i,b in enumerate(frames["M15"]) if parse(b["datetime"])>parse(r["frozen_at"])),len(frames["M15"]))
                if len(frames["M15"])-start<engine.FUTURE:return {"state":"collecting_forward","asset_errors":{}}
                end=start+engine.FUTURE;frames["M15"]=frames["M15"][:end]
                result=await asyncio.to_thread(compare,frames,rows,art,start,end)
                result["evaluation_hash"]=digest(frames["M15"][start:end])
                await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").update({"forward":result,"evaluated_at":mp.now().isoformat()}).eq("id",r["id"]).eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",VERSION).is_("evaluated_at","null").execute())
                return {"state":"evaluated","asset_errors":{}}
            frames=await asyncio.to_thread(native.load)
            if len(frames["M15"])<1200:return {"state":"collecting_history","asset_errors":{}}
            artifact,metrics=await asyncio.to_thread(train,frames,rows)
            if not artifact:return {**metrics,"asset_errors":{}}
            await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":mp.now().date().isoformat(),"frozen_at":mp.now().isoformat(),"artifact":artifact,"historical":metrics},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            return {"state":"frozen","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_context_sequential":type(exc).__name__}}
