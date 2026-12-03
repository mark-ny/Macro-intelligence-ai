"""Independent bounded specialist models and frozen strategy selection.

Price-derived evidence only; no claims of institutional positioning or order flow.
Each specialist learns its own smoothed empirical outcome model. A chronological
holdout scores only examples whose entry occurred after the training cutoff.
"""
from math import isfinite
from app.services import tickerall_service as feed
from app.services.continuous_learning_service import digest
from app.services.intraday_models_service import MODELS

VERSION="gold-specialists-v1"
MIN_TRAIN=40
MIN_TEST=20
MIN_CONTEXT=10
SPECIALISTS=("structure","liquidity","execution","regime","strategy")

def context(p):
    side=p.get("side")
    model=p.get("model")
    regime=p.get("entry_regime")
    if side not in (-1,1) or model not in MODELS or regime not in ("aligned_normal","aligned_volatile"):return None
    rr=p.get("net_rr")
    if not isinstance(rr,(int,float)) or not isfinite(rr) or rr<1.5:return None
    return {"structure":str(side),"liquidity":model,
        "execution":"rr_2plus" if rr>=2 else "rr_1_5_to_2",
        "regime":regime,"strategy":f"{model}|{side}|{regime}"}

def examples(rows,cutoff):
    out=[];seen=set()
    for row in rows[:500]:
        p=row.get("payload") or {}
        if row.get("kind") not in ("closed","coverage_unknown") or not p.get("policy_id") or not p.get("id") or p["id"] in seen:continue
        try:
            entry=feed.parse(p["opened_at"]);closed=feed.parse(p["closed_at"])
            if entry>=closed or closed>cutoff or feed.parse(row["event_at"])>cutoff:continue
        except (KeyError,ValueError,TypeError,feed.FeedError):continue
        c=context(p)
        if not c:continue
        pnl=p.get("pnl");risk=p.get("risk_usd")
        known=row["kind"]=="closed" and isinstance(pnl,(int,float)) and isfinite(pnl) and isinstance(risk,(int,float)) and isfinite(risk) and risk>0
        # Unknown and operator exits are failures for target-success calibration,
        # but never invent their returns.
        win=int(known and p.get("reason")=="target" and pnl>0)
        out.append({"id":p["id"],"entry":entry,"closed":closed,"context":c,"win":win,"net_r":max(-5.,min(5.,pnl/risk)) if known else None})
        seen.add(p["id"])
    return sorted(out,key=lambda x:(x["closed"],x["id"]))

def train(items):
    tables={s:{} for s in SPECIALISTS}
    for e in items:
        for specialist,key in e["context"].items():
            b=tables[specialist].setdefault(key,{"n":0,"wins":0,"known":0,"net_r":0.})
            b["n"]+=1;b["wins"]+=e["win"]
            if e["net_r"] is not None:b["known"]+=1;b["net_r"]+=e["net_r"]
    return tables

def predict(c,tables):
    votes={}
    for name in SPECIALISTS:
        b=tables.get(name,{}).get(c[name])
        if b and b["n"]>=MIN_CONTEXT:
            votes[name]={"score":(b["wins"]+2)/(b["n"]+4),"n":b["n"],
                         "mean_known_r":b["net_r"]/b["known"] if b["known"] else None}
    # Correlated specialists are not independent evidence. Equal averaging is
    # deliberately fixed, and no number is emitted with sparse coverage.
    score=sum(v["score"] for v in votes.values())/len(votes) if len(votes)>=3 else None
    return score,votes

def calibration(pairs):
    if not pairs:return {"samples":0,"brier":None,"baseline_brier":None,"bins":[]}
    n=len(pairs);bins=[]
    for i in range(10):
        subset=[(p,y) for p,y in pairs if min(9,int(p*10))==i]
        if subset:bins.append({"bin":i,"n":len(subset),"mean_score":sum(p for p,y in subset)/len(subset),"observed":sum(y for p,y in subset)/len(subset)})
    return {"samples":n,"brier":sum((p-y)**2 for p,y in pairs)/n,
            "baseline_brier":sum((.5-y)**2 for p,y in pairs)/n,"bins":bins,
            "calibration_error":sum(b["n"]*abs(b["mean_score"]-b["observed"]) for b in bins)/n}

def fit(rows,cutoff):
    data=examples(rows,cutoff)
    split=int(len(data)*.7)
    result={"version":VERSION,"examples":len(data),"state":"collecting","trained_at":feed.iso(cutoff),"tables":{},"holdout":{"samples":0},"training_hash":digest([])}
    if split<MIN_TRAIN or len(data)-split<MIN_TEST:return result
    development=data[:split];boundary=development[-1]["closed"]
    holdout=[e for e in data[split:] if e["entry"]>boundary]
    tables=train(development)
    pairs=[]
    for e in holdout:
        p,_=predict(e["context"],tables)
        if p is not None:pairs.append((p,e["win"]))
    report=calibration(pairs)
    result.update({"tables":tables,"holdout":report,"training_examples":len(development),"training_hash":digest([[e["id"],e["context"],e["win"],e["net_r"]] for e in development]),
                   "state":"screened" if report["samples"]>=MIN_TEST and report["brier"]<report["baseline_brier"] else "not_screened"})
    return result

def rank(candidates,artifact):
    out=[]
    for p in candidates:
        c=context(p)
        if not c:continue
        score,votes=predict(c,artifact["tables"])
        if score is None:continue
        # A strategy-specific negative known return is an abstention, not
        # evidence to reverse the direction.
        strategy=votes.get("strategy",{})
        if strategy.get("mean_known_r") is not None and strategy["mean_known_r"]<=0:continue
        out.append({**p,"specialist_score":score,"specialist_votes":votes,"specialist_context":c,"specialist_version":VERSION})
    return sorted(out,key=lambda p:(p["specialist_score"],p["net_rr"]),reverse=True)
