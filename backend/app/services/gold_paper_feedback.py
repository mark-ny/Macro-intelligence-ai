"""Frozen learning from actual virtual-trade outcomes, not imagined market fills.

Bounded empirical outcome model over strategy, direction and observed
entry regime. Historical journal examples are selected-policy observations,
not randomized experiments; estimates are research scores, not calibrated
probabilities for unobserved setups.
"""
from math import isfinite
from app.database import get_supabase
from app.services import tickerall_service as feed
from app.services.intraday_models_service import MODELS

VERSION="paper-outcome-feedback-v1"
MAX_ROWS=500
MIN_EXAMPLES=20
MIN_BUCKET=8
REGIMES=("aligned_normal","aligned_volatile","mixed","range","unavailable")

def regime(state,gate):
    if state is None:return "unavailable"
    if gate:return "aligned_volatile" if state[-1] else "aligned_normal"
    return "range" if state[:3]==(1,1,1) else "mixed"

def context_key(model,side,market_regime):
    if model not in MODELS or side not in (-1,1) or market_regime not in REGIMES[:2]:return None
    return f"{model}|{side}|{market_regime}"

def fit(rows,cutoff,context_fn=context_key):
    from app.services.continuous_learning_service import digest
    buckets={};examples=[];seen=set()
    for row in rows[:MAX_ROWS]:
        p=row.get("payload") or {};kind=row.get("kind")
        if kind not in ("closed","coverage_unknown") or not p.get("policy_id") or not p.get("id") or p["id"] in seen:continue
        try:
            if feed.parse(row["event_at"])>cutoff or feed.parse(p["closed_at"])>cutoff or feed.parse(p["opened_at"])>=feed.parse(p["closed_at"]):continue
        except (KeyError,TypeError,ValueError,feed.FeedError):continue
        k=context_fn(p.get("model"),p.get("side"),p.get("entry_regime"))
        if not k:continue
        pnl=p.get("pnl");risk=p.get("risk_usd")
        known=kind=="closed" and isinstance(pnl,(int,float)) and isfinite(pnl) and isinstance(risk,(int,float)) and isfinite(risk) and risk>0
        # Infrastructure gaps and operator intervention are logged separately;
        # they are not interpreted as evidence of the setup's market edge.
        if not known or p.get("reason") in ("admin_pause","daily_loss_guard"):continue
        seen.add(p["id"])
        win=p.get("reason")=="target" and pnl>0
        reward=max(-5.,min(5.,pnl/risk))
        b=buckets.setdefault(k,{"n":0,"wins":0,"net_r":0.0})
        b["n"]+=1;b["wins"]+=int(win);b["net_r"]+=reward
        examples.append([row["event_id"],k,int(win),reward])
    return {"version":VERSION,"examples":len(examples),"training_hash":digest(examples),
            "trained_at":feed.iso(cutoff),"buckets":buckets,
            "state":"trained" if len(examples)>=MIN_EXAMPLES else "collecting_feedback"}

def load(symbol,cutoff):
    rows=(get_supabase().table("broker_paper_journal").select("event_id,event_at,kind,payload")
          .eq("dataset",feed.dataset()).eq("symbol",symbol).in_("kind",["closed","coverage_unknown"])
          .lte("event_at",feed.iso(cutoff)).order("event_at",desc=True).limit(MAX_ROWS).execute().data)
    return fit(rows,cutoff)

def score(model,side,market_regime,artifact):
    k=context_key(model,side,market_regime)
    b=artifact.get("buckets",{}).get(k) if artifact and k else None
    n=b["n"] if b else 0
    if not b or n<MIN_BUCKET:return {"samples":n,"score":None,"mean_net_r":None,"decision":"insufficient_context"}
    # Beta(2,2) shrinkage; no claim of calibrated predictive probability.
    rate=(b["wins"]+2)/(n+4);mean=b["net_r"]/n
    return {"samples":n,"score":round(rate,4),"mean_net_r":round(mean,4),
            "decision":"avoid_observed_weak_context" if mean<=0 or rate<.5 else "prefer_observed_context"}

def rank(candidates,market_regime,artifact):
    out=[]
    for p in candidates:
        evidence=score(p["model"],p["side"],market_regime,artifact)
        if evidence["decision"]=="avoid_observed_weak_context":continue
        out.append({**p,"entry_regime":market_regime,"feedback_evidence":evidence})
    return sorted(out,key=lambda p:(p["feedback_evidence"]["score"] is not None,
        p["feedback_evidence"]["score"] or 0,p.get("net_rr",0)),reverse=True)
