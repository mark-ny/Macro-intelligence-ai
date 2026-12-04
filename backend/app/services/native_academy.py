"""Separate native intraday Academy; daily Academy gates remain unchanged.

The first native frozen cohort is the fixed reference. Level 10 observes
non-overlapping complete M15 windows strictly after freeze; no selection
on results, no reconstructed forecasts and no automatic production promotion.
"""
import asyncio
from datetime import timedelta
from statistics import mean
import numpy as np
from app.database import get_supabase
from app.services import tickerall_service as feed,gold_broker_learning as gold,marginpad_service as mp,marginpad_learning as nasdaq
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE
VERSION="native-academy-window-v1"
REVIEW="native-academy-review-v1"
WINDOWS=60
BARS=17
LOCK=asyncio.Lock()

def provider(track):
    if track=="gold":
        return gold, gold.read,feed.dataset(),gold.symbol()
    if track=="nasdaq":
        return nasdaq,mp.rows,mp.dataset(),mp.symbol()
    raise ValueError("UnknownTrack")

def query(dataset,symbol,version,fields="*"):
    return get_supabase().table("broker_learning_cohorts").select(fields).eq("dataset",dataset).eq("symbol",symbol).eq("version",version)

def enabled(track):
    return feed.configured() and bool(gold.symbol()) if track=="gold" else mp.enabled()

def reference(track):
    engine,read,dataset,symbol=provider(track)
    rows=query(dataset,symbol,engine.VERSION).order("frozen_at").limit(12).execute().data
    attempts=query(dataset,symbol,VERSION,"artifact,historical").order("frozen_at").limit(12).execute().data
    ended={r["artifact"]["reference_id"] for r in attempts if r["historical"]["state"] in ("no_demonstrated_edge","level9_not_met")}
    # Keep an active or successful reference pinned; only failed cohorts
    # allow a later independently frozen cohort, never pooling evidence.
    return next((r for r in rows if r["id"] not in ended),rows[-1] if rows else None)

def joined(read,art):
    return {f:ctx+read(f,2400 if f=="M15" else 1200,ctx[-1]["datetime"],True) for f,ctx in art["context"].items() if ctx}

def windows(frames,feature_fn,art,frozen):
    bars=frames["M15"];d=feature_fn(frames);q=np.asarray(art["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("InvalidFrozenPolicy")
    start=next((i for i,b in enumerate(bars) if feed.parse(b["datetime"])>feed.parse(frozen)),len(bars))
    samples=[];i=start+gold.FUTURE;gaps=0
    while i+BARS<=len(bars) and len(samples)<WINDOWS:
        chunk=bars[i:i+BARS]
        if any(b-a!=timedelta(minutes=15) for a,b in zip(d[1][i:i+BARS-1],d[1][i+1:i+BARS])):
            gaps+=1;i+=BARS;continue
        result=gold.evaluate(d,bars,q,i,i+BARS)
        samples.append({"start":chunk[0]["datetime"],"end":chunk[-1]["datetime"],"hash":digest(chunk),"candidate":result["candidate_mean_pct"],"baseline":result["baseline_mean_pct"],"exposed":result["exposed_steps"],"valid":result["valid_steps"]})
        i+=BARS
    c=[x["candidate"] for x in samples];b=[x["baseline"] for x in samples];delta=[x-y for x,y in zip(c,b)]
    # Block resampling across chronological window-level differences (not IID).
    rng=np.random.default_rng(908);lower=None
    if len(delta)==WINDOWS:
        starts=rng.integers(0,len(delta)-5+1,size=(400,12))
        draws=np.asarray(delta)[starts[:,:,None]+np.arange(5)].reshape(400,60).mean(axis=1)
        lower=float(np.percentile(draws,5))
    def dd(v):
        curve=np.r_[0,np.cumsum(v)];return float(np.max(np.maximum.accumulate(curve)-curve))
    exposed=sum(x["exposed"] for x in samples);valid=sum(x["valid"] for x in samples)
    passed=len(samples)==WINDOWS and exposed>=60 and valid>=480 and mean(c)>0 and lower is not None and lower>0 and dd(c)<=dd(b)
    return {"state":"review_required" if passed else "no_demonstrated_edge" if len(samples)==WINDOWS else "collecting_forward","windows":len(samples),"required":WINDOWS,"window_bars":BARS,"post_freeze_bars":len(bars)-start,"reserved_level9_bars":gold.FUTURE,"excluded_discontinuous_windows":gaps,"exposed_steps":exposed,"valid_steps":valid,"candidate_mean_pct":mean(c) if c else None,"baseline_mean_pct":mean(b) if b else None,"block_lower_pct":lower,"candidate_drawdown":dd(c),"baseline_drawdown":dd(b),"evidence_hash":digest(samples),"samples":samples,"automatic_promotion":False}

def report(track):
    if not enabled(track):return {"track":track,"state":"disabled"}
    engine,read,dataset,symbol=provider(track);ref=reference(track)
    if not ref:return {"track":track,"symbol":symbol,"state":"awaiting_frozen_model"}
    saved=query(dataset,symbol,VERSION,"artifact,historical").eq("observation_date",ref["observation_date"]).limit(1).execute().data
    f=ref.get("forward") or {};level9=bool(f.get("status")=="review_required" and f.get("valid_steps",0)>=100 and f.get("exposed_steps",0)>=30 and f.get("gap_exposure_steps")==0 and f.get("evaluation_hash"))
    later=read("M15",320,ref["frozen_at"],True)
    observed=sum(feed.parse(b["datetime"])>feed.parse(ref["frozen_at"]) for b in later)
    progress=saved[0]["historical"] if saved and saved[0]["artifact"]["reference_id"]==ref["id"] else {"state":"collecting_forward","windows":0,"required":WINDOWS}
    reviews=query(dataset,symbol,REVIEW,"artifact").eq("observation_date",ref["observation_date"]).limit(1).execute().data
    approved=bool(level9 and progress["state"]=="review_required" and reviews and reviews[0]["artifact"]["reference_id"]==ref["id"] and reviews[0]["artifact"]["evidence_hash"]==progress.get("evidence_hash"))
    return {"track":track,"symbol":symbol,"state":"active","reference_id":ref["id"],"reference_date":ref["observation_date"],"frozen_at":ref["frozen_at"],"level9":{"passed":level9,"state":f.get("status","collecting_forward"),"observed":observed,"required":320,"valid_steps":f.get("valid_steps",0),"exposed_steps":f.get("exposed_steps",0),"candidate_mean_pct":f.get("candidate_mean_pct"),"baseline_mean_pct":f.get("baseline_mean_pct"),"competition":{"incumbent":f.get("candidate_mean_pct"),"replay":(f.get("experience_replay") or {}).get("candidate_mean_pct"),"replay_state":(f.get("experience_replay") or {}).get("comparison"),"loss_reasons":f.get("loss_reasons",{})}},"level10":{**{k:v for k,v in progress.items() if k!="samples"},"passed":approved,"review_ready":level9 and progress["state"]=="review_required","reviewed":approved},"automatic_promotion":False,"methodology":"Separate native track, chronologically pinned frozen model, next cohort only after failure; 320 post-freeze bars for sequential evaluation; 60 later disjoint 17-bar windows after the first 320 reserved bars, with modeled costs, block resampling, coverage and exposure requirements. Research only; not equivalent to daily Academy completion."}

def collect(track):
    if not enabled(track):return {"state":"disabled"}
    engine,read,dataset,symbol=provider(track);ref=reference(track)
    if not ref:return {"state":"awaiting_frozen_model"}
    old=query(dataset,symbol,VERSION,"id,artifact,historical").eq("observation_date",ref["observation_date"]).limit(1).execute().data
    if old and old[0]["historical"]["state"]!="collecting_forward":return {"state":old[0]["historical"]["state"]}
    f=ref.get("forward") or {}
    if ref.get("forward") is not None and f.get("status")!="review_required":
        progress={"state":"level9_not_met","windows":0,"required":WINDOWS,"samples":[],"evidence_hash":digest([])}
    else:
        frames=joined(read,ref["artifact"])
        if set(frames)!={"M15","H1","H4"}:return {"state":"collecting_history"}
        progress=windows(frames,engine.features,ref["artifact"],ref["frozen_at"])
    db=get_supabase();artifact={"reference_id":ref["id"],"frozen_at":ref["frozen_at"]}
    if old:
        if old[0]["artifact"]!=artifact:raise ValueError("ReferenceChanged")
        # Never rewrite already observed window prefixes if the provider revises or backfills history.
        previous=old[0]["historical"].get("samples",[])
        if progress["state"]!="level9_not_met" and progress["samples"][:len(previous)]!=previous:raise ValueError("FrozenWindowPrefixChanged")
        db.table("broker_learning_cohorts").update({"historical":progress}).eq("id",old[0]["id"]).eq("dataset",dataset).eq("symbol",symbol).eq("version",VERSION).eq("historical->>state","collecting_forward").execute()
    else:
        db.table("broker_learning_cohorts").upsert({"dataset":dataset,"symbol":symbol,"version":VERSION,"observation_date":ref["observation_date"],"frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":progress},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    return {"state":progress["state"],"windows":progress["windows"]}

async def refresh():
    async with LOCK:
        result={};errors={}
        for track in ("gold","nasdaq"):
            try:result[track]=await asyncio.to_thread(collect,track)
            except Exception as exc:errors[track]=type(exc).__name__
        return {"tracks":result,"asset_errors":errors}

def review(track,note):
    if len(note.strip())<20:raise ValueError("ReviewNoteRequired")
    r=report(track)
    if not r.get("level10",{}).get("review_ready"):raise ValueError("IndependentEvidenceNotMatured")
    _,_,dataset,symbol=provider(track)
    saved=get_supabase().table("broker_learning_cohorts").upsert({"dataset":dataset,"symbol":symbol,"version":REVIEW,"observation_date":r["reference_date"],"frozen_at":feed.iso(feed.now()),"artifact":{"reference_id":r["reference_id"],"evidence_hash":r["level10"]["evidence_hash"],"note":note.strip()},"historical":{"reviewed":True,"automatic_promotion":False}},on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    return {"state":"review_recorded" if saved.data else "already_reviewed_today","automatic_promotion":False}
