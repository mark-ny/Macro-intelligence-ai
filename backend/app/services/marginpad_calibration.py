"""Prequential same-policy probability research; no alert gate changes."""
from datetime import timedelta
from math import isfinite
from app.services.tickerall_service import parse
from app.services.continuous_learning_service import digest

VERSION="nas100-prequential-beta-v1"
MIN=30
def forecast(rows,cutoff):
    known=[]
    for r in rows:
        f=r.get("forward")
        if not f or not r.get("evaluated_at"):continue
        if not cutoff-timedelta(days=365)<=parse(r["frozen_at"])<cutoff:continue
        if not parse(r["frozen_at"])<=parse(r["evaluated_at"])<cutoff:continue
        known.append((r["frozen_at"],f.get("target_win") is True))
    known.sort()
    if len(known)<MIN:return None
    return {"version":VERSION,"probability":(sum(w for _,w in known)+2)/(len(known)+4),"training_attempts":len(known),"training_hash":digest(known),"frozen_at":cutoff.isoformat()}

def evaluate(rows,now):
    pairs=[]
    for r in rows:
        f=r.get("forward");pred=(r.get("artifact") or {}).get("probability_forecast")
        if not f or not pred or pred.get("version")!=VERSION or not r.get("evaluated_at"):continue
        if not now-timedelta(days=365)<=parse(r["frozen_at"])<=parse(r["evaluated_at"])<=now:continue
        if parse(pred["frozen_at"])!=parse(r["frozen_at"]):continue
        p=pred.get("probability")
        if type(p) not in (int,float) or not isfinite(p) or not 0<=p<=1 or pred.get("training_attempts",0)<MIN:continue
        pairs.append((p,int(f.get("target_win") is True)))
    bins=[]
    for i in range(10):
        b=[(p,y) for p,y in pairs if min(9,int(p*10))==i]
        if b:bins.append({"bin":i,"n":len(b),"mean_predicted":sum(p for p,y in b)/len(b),"observed":sum(y for p,y in b)/len(b)})
    n=len(pairs);brier=sum((p-y)**2 for p,y in pairs)/n if n else None
    return {"state":"review_required" if n>=100 and brier<.25 else "collecting_or_no_edge","samples":n,"minimum_review_samples":100,"brier":brier,"uninformed_brier":.25,"bins":bins,"methodology":"Same frozen policy; all resolved attempts including unfilled and unknown count as non-target wins. Prior resolved outcomes only. No claim of individual signal calibration or automatic promotion."}
