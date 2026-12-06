"""Independent MarginPad NAS100 academy: native-frame Q learning and frozen evaluation."""
import asyncio
from datetime import timedelta
from bisect import bisect_right
import numpy as np
from app.database import get_supabase
from app.services import marginpad_service as mp,gold_broker_learning as engine
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE
from app.services.tickerall_service import parse
import logging

VERSION="marginpad-nas100-native-q-v1"
def cohorts(fields="*"):return mp.scoped("broker_learning_cohorts",fields).eq("version",VERSION).order("observation_date",desc=True)
def load():return {f:mp.rows(f,n) for f,n in (("M15",2400),("H1",1500),("H4",600))}
def features(frames):
    # NAS100 cash-session reference is not a 24h futures series. Allow
    # higher-frame lookback across sessions, never fabricate intermediate
    # bars, require recent completed higher frames and 20 consecutive M15s.
    bars=frames["M15"];hours=frames["H1"];four=frames["H4"]
    stamps=[parse(b["datetime"]) for b in bars]
    prices=np.asarray([b["close"] for b in bars],dtype=float)
    ends=[[parse(x["datetime"])+timedelta(minutes=minutes) for x in group] for group,minutes in ((hours,60),(four,240))]
    states=[];gates=[]
    for i,t in enumerate(stamps):
        end=t+timedelta(minutes=15);h,k=[bisect_right(e,end)-1 for e in ends]
        valid=i>=20 and h>=3 and k>=3 and all(b-a==timedelta(minutes=15) for a,b in zip(stamps[i-20:i],stamps[i-19:i+1]))
        if valid:
            valid=(end-ends[0][h]<timedelta(hours=2) and end-ends[1][k]<timedelta(hours=18)
                and ends[0][h]-ends[0][h-3]<=timedelta(days=4) and ends[1][k]-ends[1][k-3]<=timedelta(days=10))
        if not valid:states.append(None);gates.append(0);continue
        a=engine.bucket(prices[i],prices[i-8],.001);b=engine.bucket(hours[h]["close"],hours[h-3]["close"],.002);c=engine.bucket(four[k]["close"],four[k-3]["close"],.003)
        vol=int(float(np.std(np.diff(np.log(prices[i-20:i+1]))))>=.001)
        states.append((a,b,c,vol));gates.append(a-1 if a==b==c else 0)
    return prices,stamps,states,gates

def forward(artifact,frozen):
    merged={f:ctx+mp.rows(f,1200,ctx[-1]["datetime"],True) for f,ctx in artifact["context"].items() if ctx}
    if set(merged)!=set(mp.LEARNING):return None
    bars=merged["M15"];start=next((i for i,b in enumerate(bars) if parse(b["datetime"])>parse(frozen)),len(bars))
    if len(bars)-start<engine.FUTURE:return None
    end=start+engine.FUTURE;merged["M15"]=bars[:end]
    d=features(merged);q=np.asarray(artifact["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid frozen policy")
    result=engine.evaluate(d,bars[:end],q,start,end)
    rule=artifact.get("rule")
    result["status"]="review_required" if result["valid_steps"]>=100 and result["exposed_steps"]>=30 and result["gap_exposure_steps"]==0 and (result["candidate_mean_pct"] or 0)>max(0,result["baseline_mean_pct"] or 0) and result["candidate_drawdown_pct"]<=result["baseline_drawdown_pct"] else "no_demonstrated_edge"
    result["evaluation_hash"]=digest(bars[start:end]);result["automatic_promotion"]=False
    if rule:
        from app.services.proxy_signal_evidence import measure
        result["signal_evidence"]=measure(bars[:end],engine.event_map(bars[:end],d[3]),{**rule,"entry":"next_open"},d,q,start,end)
    if artifact.get("regime_strategy"):
        from app.services import regime_strategy
        result["regime_strategy"]=regime_strategy.forward(artifact["regime_strategy"],bars[:end],engine.event_map(bars[:end],d[3]),d,rule,start,end)
    if artifact.get("entry_timing"):
        from app.services import native_entry_timing
        result["entry_timing"]=native_entry_timing.compare(artifact["entry_timing"],bars[:end],engine.event_map(bars[:end],d[3]),start,end)
    if artifact.get("adaptive_exit_rule") and rule:
        events=engine.event_map(bars[:end],d[3]);adaptive=engine.simulate(bars[:end],events,artifact["adaptive_exit_rule"],start,end);base=engine.simulate(bars[:end],events,rule,start,end)
        result["adaptive_exit_challenger"]={"rule":artifact["adaptive_exit_rule"],"forward":adaptive,"incumbent":base,"state":"review_only" if adaptive["trades"]>=10 and base["trades"]>=10 and not adaptive["unresolved"] and not base["unresolved"] and adaptive["net_sum_pct"]>max(0,base["net_sum_pct"]) else "no_demonstrated_edge","automatic_promotion":False}
    challenger=artifact.get("experience_replay")
    if challenger:
        cq=np.asarray(challenger["q"],dtype=float)
        if cq.shape!=SHAPE or not np.isfinite(cq).all():raise ValueError("Invalid replay policy")
        result["experience_replay"]=engine.challenger_comparison(d,bars[:end],cq,result,start,end,challenger["training"])
    if artifact.get("retention_challenger"):
        from app.services import native_retention
        result["retention_challenger"]=native_retention.compare(d,bars[:end],artifact["retention_challenger"],result,start,end)
    return result

async def refresh():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    async with engine.LOCK:
        try:
            frames=await asyncio.to_thread(load);bars=frames["M15"]
            counts={f:len(b) for f,b in frames.items()}
            if len(bars)<1200 or counts["H1"]<24 or counts["H4"]<12:return {"state":"collecting_history","counts":counts,"asset_errors":{}}
            if mp.now()-parse(bars[-1]["datetime"])>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
            data=await asyncio.to_thread(lambda:cohorts().limit(1).execute().data);latest=data[0] if data else None
            if latest and latest["forward"] is None:
                out=await asyncio.to_thread(forward,latest["artifact"],latest["frozen_at"])
                if out is None:return {"state":"collecting_forward","asset_errors":{}}
                await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").update({"forward":out,"evaluated_at":mp.now().isoformat()}).eq("id",latest["id"]).eq("dataset",mp.dataset()).eq("symbol",mp.symbol()).eq("version",VERSION).is_("evaluated_at","null").execute())
            if latest and (sum(parse(b["datetime"])>parse(latest["artifact"]["trained_through"]) for b in bars)<engine.RETRAIN or latest["observation_date"]==bars[-1]["datetime"][:10]):return {"state":"awaiting_new_bars","asset_errors":{}}
            artifact,historical=await asyncio.to_thread(engine.fit,frames,features)
            if historical["valid_feature_bars"]<200 or historical["valid_steps"]<50:return {"state":"insufficient_aligned_coverage","valid_features":historical["valid_feature_bars"],"holdout_valid_steps":historical["valid_steps"],"asset_errors":{}}
            audit=historical["learning_audit"]
            if latest:
                previous=latest["artifact"]
                audit["previous_training_hash"]=previous.get("training_hash")
                audit["new_training_data"]=audit["training_hash"]!=previous.get("training_hash")
                audit["incumbent_weights_changed"]=audit["incumbent_weight_hash"]!=digest(previous["q"])
                prior_replay=previous.get("experience_replay")
                audit["replay_weights_changed"]=audit["replay_weight_hash"]!=digest(prior_replay["q"]) if prior_replay else None
            from app.services import native_retention
            retained=await asyncio.to_thread(native_retention.fit,frames,features,latest)
            if retained:
                artifact["retention_challenger"]=retained
                historical["retention_challenger"]={k:v for k,v in retained.items() if k!="q"}
            artifact["provider"]="marginpad";artifact["instrument"]=mp.symbol()
            await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":bars[-1]["datetime"][:10],"frozen_at":mp.now().isoformat(),"artifact":artifact,"historical":historical},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            # Confirm the stored artifact matches the trained weights. Do not
            # claim a model was saved merely because an upsert was attempted.
            saved=await asyncio.to_thread(lambda:cohorts("artifact,historical").eq("observation_date",bars[-1]["datetime"][:10]).limit(1).execute().data)
            if not saved:raise RuntimeError("ModelPersistenceMissing")
            actual=saved[0]["artifact"];audit=saved[0]["historical"]["learning_audit"]
            if digest(actual["q"])!=audit["incumbent_weight_hash"] or digest(actual["experience_replay"]["q"])!=audit["replay_weight_hash"]:raise RuntimeError("ModelPersistenceHashMismatch")
            memory=actual.get("retention_challenger")
            if memory and digest(memory["q"])!=memory["weight_hash"]:raise RuntimeError("RetentionPersistenceHashMismatch")
            if audit["incumbent_nonzero_weights"]==0 or audit["replay_nonzero_weights"]==0:return {"state":"frozen_no_nonzero_weights","audit":audit,"asset_errors":{}}
            return {"state":"frozen_verified","audit":audit,"asset_errors":{}}
        except Exception as exc:
            logging.getLogger(__name__).warning("MarginPad learning failed: %s",type(exc).__name__)
            return {"state":"failed","asset_errors":{"marginpad_learning":type(exc).__name__}}

def report():
    if not mp.enabled():return {"state":"disabled","history":[]}
    rows=cohorts("id,observation_date,frozen_at,historical,forward").limit(3).execute().data
    return {"state":"research_only","history":rows,"minimum_m15":1200,"automatic_promotion":False,"methodology":"Separate NAS100 cash-session reference; causal completed higher-frame lookback may span sessions. M15 contiguous warmup; no fabricated session bars. Frozen Q/replay policies. Cost approximation, no broker fills. 320-bar forward screen cannot establish long-duration 80% accuracy."}
