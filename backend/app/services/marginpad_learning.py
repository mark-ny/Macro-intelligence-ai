"""Independent MarginPad NAS100 academy: native-frame Q learning and frozen evaluation."""
import asyncio
from datetime import timedelta
import numpy as np
from app.database import get_supabase
from app.services import marginpad_service as mp,gold_broker_learning as engine
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE
from app.services.tickerall_service import parse

VERSION="marginpad-nas100-native-q-v1"
def cohorts(fields="*"):return mp.scoped("broker_learning_cohorts",fields).eq("version",VERSION).order("observation_date",desc=True)
def load():return {f:mp.rows(f,n) for f,n in (("M15",2400),("H1",1500),("H4",600))}
def forward(artifact,frozen):
    merged={f:ctx+mp.rows(f,1200,ctx[-1]["datetime"],True) for f,ctx in artifact["context"].items() if ctx}
    if set(merged)!=set(mp.LEARNING):return None
    bars=merged["M15"];start=next((i for i,b in enumerate(bars) if parse(b["datetime"])>parse(frozen)),len(bars))
    if len(bars)-start<engine.FUTURE:return None
    end=start+engine.FUTURE;merged["M15"]=bars[:end]
    d=engine.features(merged);q=np.asarray(artifact["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid frozen policy")
    result=engine.evaluate(d,bars[:end],q,start,end)
    rule=artifact.get("rule")
    result["status"]="review_required" if result["valid_steps"]>=100 and result["exposed_steps"]>=30 and result["gap_exposure_steps"]==0 and (result["candidate_mean_pct"] or 0)>max(0,result["baseline_mean_pct"] or 0) and result["candidate_drawdown_pct"]<=result["baseline_drawdown_pct"] else "no_demonstrated_edge"
    result["evaluation_hash"]=digest(bars[start:end]);result["automatic_promotion"]=False
    if rule:
        from app.services.proxy_signal_evidence import measure
        result["signal_evidence"]=measure(bars[:end],engine.event_map(bars[:end],d[3]),{**rule,"entry":"next_open"},d,q,start,end)
    challenger=artifact.get("experience_replay")
    if challenger:
        cq=np.asarray(challenger["q"],dtype=float)
        if cq.shape!=SHAPE or not np.isfinite(cq).all():raise ValueError("Invalid replay policy")
        result["experience_replay"]=engine.challenger_comparison(d,bars[:end],cq,result,start,end,challenger["training"])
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
            artifact,historical=await asyncio.to_thread(engine.fit,frames)
            if historical["valid_feature_bars"]<200 or historical["valid_steps"]<50:return {"state":"insufficient_aligned_coverage","asset_errors":{}}
            artifact["provider"]="marginpad";artifact["instrument"]=mp.symbol()
            await asyncio.to_thread(lambda:get_supabase().table("broker_learning_cohorts").upsert({"dataset":mp.dataset(),"symbol":mp.symbol(),"version":VERSION,"observation_date":bars[-1]["datetime"][:10],"frozen_at":mp.now().isoformat(),"artifact":artifact,"historical":historical},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            return {"state":"frozen","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"marginpad_learning":type(exc).__name__}}

def report():
    if not mp.enabled():return {"state":"disabled","history":[]}
    rows=cohorts("id,observation_date,frozen_at,historical,forward").limit(3).execute().data
    return {"state":"research_only","history":rows,"minimum_m15":1200,"automatic_promotion":False,"methodology":"Separate NAS100 provider dataset and frozen Q/replay policies. Cost approximation, no broker fills. 320-bar forward screen cannot establish long-duration 80% accuracy."}
