"""Prospective, model-specific signal qualification. Research, never broker orders.

The target is a target-before-stop success rate, not a confidence score.
Unknown, flat, timeout and operator exits count as failures for this metric.
Existing paper records without policy IDs are excluded, not relabeled.
"""
from math import sqrt,isfinite
from datetime import timedelta
from app.services.continuous_learning_service import digest
from app.services import tickerall_service as feed
import numpy as np
from app.services import gold_broker_learning as learning,gold_paper_feedback as feedback,gold_specialists as specialists
from app.services.intraday_learning_service import SHAPE,action

TARGET=.80
MIN_OUTCOMES=100
MIN_DAYS=20
MAX_UNKNOWN=.05

def empty(policy_id):
    return {"policy_id":policy_id,"outcomes":0,"target_wins":0,"unknown":0,
        "net_r":0.0,"days":[],"loss_reasons":{},"recent":[]}

def record(stats,kind,event):
    """Called within the existing atomic paper-state/journal commit."""
    if not stats or event.get("policy_id")!=stats["policy_id"]:return stats
    out={**stats,"days":list(stats["days"]),"loss_reasons":dict(stats["loss_reasons"])}
    out["outcomes"]+=1
    pnl=event.get("pnl");risk=event.get("risk_usd")
    known=kind=="closed" and isinstance(pnl,(int,float)) and isfinite(pnl) and isinstance(risk,(int,float)) and isfinite(risk) and risk>0
    win=known and event.get("reason")=="target" and pnl>0
    out["target_wins"]+=int(win)
    out["unknown"]+=int(not known)
    if known:out["net_r"]+=pnl/risk
    if not win:
        reason=event.get("reason","unknown") if known else "coverage_unknown"
        out["loss_reasons"][reason]=out["loss_reasons"].get(reason,0)+1
    day=event["closed_at"][:10]
    if day not in out["days"] and len(out["days"])<366:out["days"].append(day)
    out["recent"]=[*stats.get("recent",[]),{"win":int(win),"unknown":int(not known),"net_r":pnl/risk if known else 0.0,"closed_at":event["closed_at"]}][-30:]
    score=event.get("specialist_score")
    if isinstance(score,(int,float)) and not isinstance(score,bool) and isfinite(score) and 0<=score<=1:
        cal=dict(stats.get("calibration",{}))
        cal["n"]=cal.get("n",0)+1;cal["brier_sum"]=cal.get("brier_sum",0.)+(score-int(win))**2
        bins={k:dict(v) for k,v in cal.get("bins",{}).items()}
        b=bins.setdefault(str(min(9,int(score*10))),{"n":0,"predicted_sum":0.,"wins":0})
        b["n"]+=1;b["predicted_sum"]+=score;b["wins"]+=int(win)
        cal["bins"]=bins;out["calibration"]=cal
    from app.services import signal_context_evidence as context
    return context.gold_record(out,event,win,known,pnl,risk)

def evidence(stats,now=None):
    n=stats["outcomes"] if stats else 0
    w=stats["target_wins"] if stats else 0
    u=stats["unknown"] if stats else 0
    days=len(stats["days"]) if stats else 0
    if not 0<=w<=n or not 0<=u<=n or not isfinite(stats["net_r"] if stats else 0):
        raise ValueError("Invalid policy evidence")
    p=w/n if n else None
    z=1.96
    lower=(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n) if n else None
    mean_r=stats["net_r"]/n if n else None
    recent=stats.get("recent",[]) if stats else []
    rn=len(recent);rw=sum(x["win"] for x in recent);ru=sum(x["unknown"] for x in recent);rr=sum(x["net_r"] for x in recent)
    cumulative=peak=drawdown=0.0
    for item in recent:
        cumulative+=item["net_r"];peak=max(peak,cumulative);drawdown=max(drawdown,peak-cumulative)
    drift_ok=rn>=30 and rw/rn>=TARGET and ru/rn<=MAX_UNKNOWN and rr>0 and drawdown<10
    fresh=True
    if now is not None:
        try:fresh=bool(recent and timedelta(0)<=now-feed.parse(recent[-1]["closed_at"])<=timedelta(days=14))
        except (KeyError,TypeError,ValueError,feed.FeedError):fresh=False
    cal=stats.get("calibration",{}) if stats else {}
    cn=cal.get("n",0)
    calibration={"samples":cn,"brier":cal.get("brier_sum",0)/cn if cn else None,"bins":[{"bin":int(k),"n":b["n"],"mean_score":b["predicted_sum"]/b["n"],"observed":b["wins"]/b["n"]} for k,b in sorted(cal.get("bins",{}).items())]}
    specialist_policy=bool(stats and stats["policy_id"].endswith("-specialist-v1"))
    calibration_ok=not specialist_policy or (cn>=MIN_OUTCOMES and calibration["brier"]<.25)
    passed=bool(fresh and calibration_ok and drift_ok and n>=MIN_OUTCOMES and days>=MIN_DAYS and lower is not None and lower>=TARGET and u/n<=MAX_UNKNOWN and mean_r>0)
    from app.services import signal_context_evidence as context
    return {"regimes":context.report(stats.get("regime_evidence",{}) if stats else {},now or feed.now()),"policy_id":stats["policy_id"] if stats else None,"outcomes":n,"target_wins":w,"unknown":u,
        "observed_win_rate":p,"wilson_lower":max(0,lower) if lower is not None else None,"mean_net_r":mean_r,
        "distinct_days":days,"target":TARGET,"minimum_outcomes":MIN_OUTCOMES,"minimum_days":MIN_DAYS,
        "state":"threshold_met_research_only" if passed else "collecting_evidence" if n<MIN_OUTCOMES or days<MIN_DAYS else "threshold_not_met",
        "calibration":calibration,"alert_eligible":passed,"loss_reasons":stats["loss_reasons"] if stats else {},
        "fresh_evidence":fresh,"recent_drawdown_r":drawdown,"recent_outcomes":rn,"recent_win_rate":rw/rn if rn else None,"recent_mean_net_r":rr/rn if rn else None,
        "drift_state":"stale_evidence" if not fresh and rn else "stable" if drift_ok else "collecting_recent_evidence" if rn<30 else "recent_performance_below_gate"}

def policies(row):
    if not row or not row.get("forward"):return []
    artifact=row["artifact"];forward=row["forward"];out=[]
    replay=artifact.get("experience_replay")
    expert=artifact.get("specialists",{})
    if replay and (forward.get("experience_replay") or {}).get("comparison")=="review_only":
        if expert.get("state")=="screened":out.append((row["id"]+":replay-specialist-v1",replay["q"],None,expert))
        if artifact.get("paper_feedback",{}).get("state")=="trained":
            out.append((row["id"]+":replay-feedback-v1",replay["q"],artifact["paper_feedback"]))
        out.append((row["id"]+":replay",replay["q"],None))
    if forward.get("status")=="review_required":
        if expert.get("state")=="screened":out.append((row["id"]+":incumbent-specialist-v1",artifact["q"],None,expert))
        if artifact.get("paper_feedback",{}).get("state")=="trained":
            out.append((row["id"]+":incumbent-feedback-v1",artifact["q"],artifact["paper_feedback"]))
        out.append((row["id"]+":incumbent",artifact["q"],None))
    return out

def selected_policy(state):
    stats=state.get("validation")
    pinned=stats["policy_id"] if stats else None
    retired=set(state.get("retired_validation_policies",[]))
    query=learning.cohorts("id,artifact,forward,historical")
    if pinned:
        rows=query.eq("id",pinned.split(":")[0]).limit(1).execute().data
    else:
        rows=query.limit(8).execute().data
    for row in rows:
        for item in policies(row):
            policy_id,raw,feedback_artifact=item[:3]
            if policy_id in retired or (pinned and pinned!=policy_id):continue
            q=np.asarray(raw,dtype=float)
            audit=(row.get("historical") or {}).get("learning_audit",{})
            hash_key="replay_weight_hash" if ":replay" in policy_id else "incumbent_weight_hash"
            if q.shape==SHAPE and np.isfinite(q).all() and audit.get(hash_key)==digest(raw):return (policy_id,q,feedback_artifact,*item[3:])
    return None

def qualify_model(candidates,features,state,policy):
    stats=state.get("validation")
    result=evidence(stats,feed.now())
    if not policy:return [],{**result,"model_state":"awaiting_forward_validated_model","alert_eligible":False}
    policy_id,q=policy[:2]
    feedback_artifact=policy[2] if len(policy)>2 else None
    _,_,states,gates=features
    if not states or states[-1] is None or not gates[-1]:
        return [],{**result,"model_state":"unaligned","alert_eligible":False}
    vote=action(q,states[-1],0,gates[-1])
    eligible=bool(result["alert_eligible"] and result["policy_id"]==policy_id)
    selected=[{**p,"policy_id":policy_id,"model_vote":vote,"accuracy_gate":eligible} for p in candidates if vote and p["side"]==vote]
    market_regime=feedback.regime(states[-1],gates[-1])
    selected=feedback.rank(selected,market_regime,feedback_artifact)
    expert=policy[3] if len(policy)>3 else None
    if expert:selected=specialists.rank(selected,expert)
    context_gate=result["regimes"].get(market_regime,{}).get("eligible",False)
    eligible=bool(eligible and context_gate)
    selected=[{**p,"accuracy_gate":eligible,"regime_gate":result["regimes"].get(market_regime)} for p in selected]
    return selected,{**result,"specialist_model":expert.get("version") if expert else None,"market_regime":market_regime,"feedback_examples":feedback_artifact.get("examples",0) if feedback_artifact else 0,"selected_policy_id":policy_id,"model_state":"agrees" if selected else "abstains","alert_eligible":eligible and bool(selected)}
