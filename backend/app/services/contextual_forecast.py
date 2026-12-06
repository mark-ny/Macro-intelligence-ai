"""Frozen, prospective signal probability research; no changes to alert gates."""
from datetime import timedelta
from math import isfinite
from app.services.tickerall_service import parse,FeedError
from app.services.continuous_learning_service import digest

VERSION="nas100-contextual-beta-v1"
MIN=20

def key(signal):
    regime=signal.get("entry_regime")
    direction=signal.get("direction")
    if regime not in ("aligned_normal","aligned_volatile") or direction not in ("long","short"):return None
    return (regime,direction)

def forecast(rows,signal,cutoff):
    context=key(signal)
    if context is None:return None
    known=[]
    for row in rows[:366]:
        try:
            frozen=parse(row["frozen_at"]);evaluated=parse(row["evaluated_at"])
            if not cutoff-timedelta(days=365)<=frozen<=evaluated<cutoff:continue
            f=row["forward"];s=row["artifact"]["signal"]
            if not f or key(s)!=context:continue
            known.append((frozen.isoformat(),f.get("target_win") is True))
        except (KeyError,TypeError,ValueError,AttributeError,FeedError):continue
    known.sort()
    if len(known)<MIN:return None
    return {"version":VERSION,"context":list(context),"probability":(sum(w for _,w in known)+2)/(len(known)+4),"training_attempts":len(known),"training_hash":digest(known),"frozen_at":cutoff.isoformat()}

def evaluate(rows,now):
    pairs=[]
    for row in rows[:366]:
        try:
            f=row["forward"];a=row["artifact"];p=a.get("contextual_forecast");base=a.get("probability_forecast")
            if not f or not p or not base or p.get("version")!=VERSION:continue
            frozen=parse(row["frozen_at"]);evaluated=parse(row["evaluated_at"])
            if not now-timedelta(days=365)<=frozen<=evaluated<=now or parse(p["frozen_at"])!=frozen or parse(base["frozen_at"])!=frozen:continue
            if tuple(p["context"])!=key(a["signal"]) or p["training_attempts"]<MIN:continue
            x,z=p["probability"],base["probability"]
            if not all(type(v) in (float,int) and isfinite(v) and 0<=v<=1 for v in (x,z)):continue
            y=int(f.get("target_win") is True)
            pairs.append((x,z,y))
        except (KeyError,TypeError,ValueError,AttributeError,FeedError):continue
    n=len(pairs)
    brier=sum((x-y)**2 for x,_,y in pairs)/n if n else None
    baseline=sum((z-y)**2 for _,z,y in pairs)/n if n else None
    return {"state":"review_only" if n>=100 and brier<baseline else "collecting_or_no_edge","samples":n,"brier":brier,"matched_base_rate_brier":baseline,"automatic_promotion":False,"minimum_review_samples":100}
