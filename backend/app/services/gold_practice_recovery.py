"""Recovery of the isolated practice account only. Never resolve a missing fill."""
from copy import deepcopy
from datetime import timedelta
from app.services import tickerall_service as feed, gold_broker_paper as paper

MIN_QUOTES=5
MIN_SPAN=60
MAX_INTERVAL=25
MAX_UNKNOWN_DAY=3


def recover(state, latest, quote, now, session, primary_paused):
    """Only a proven coverage-gap pause can recover. No P&L is invented.

    Repeated failures retain the risk latch. A restart retains the observed
    sequence in the account state; repeated timestamps never count twice.
    """
    s=deepcopy(state)
    if primary_paused or s.get("active") or session in ("reviewed_closed","review_required"):
        if s.get("recovery",{}).get("count"):
            s["recovery"]={"state":"waiting_for_healthy_quotes","count":0}
        return s,False
    p=(latest or {}).get("payload") or {}
    if (latest or {}).get("kind")!="coverage_unknown" or p.get("reason")!="quote_coverage_gap":
        return s,False
    if s.get("pause_reason") not in (None,"quote_coverage_gap"):
        return s,False
    # Do not recover a different safety pause after a previous recovery.
    if s.get("recovered_gap_id")==latest.get("event_id"):
        return s,False
    s["pause_reason"]="quote_coverage_gap"
    risk=s.get("unknown_risk_reserve",0.)
    if (s["equity"]-risk<=s["day_start_equity"]*(1-paper.DAILY_LOSS)
            or paper.risk_fraction({**s,"equity":s["equity"]-risk},{})<=0
            or s.get("unknown_today",0)>=MAX_UNKNOWN_DAY):
        s["recovery"]={"state":"risk_limit_requires_review","count":0}
        return s,False
    if not paper.quote_valid(quote,now):
        s["recovery"]={"state":"waiting_for_healthy_quotes","count":0}
        return s,False
    t=feed.parse(quote["timestamp"])
    if t<=feed.parse(p["closed_at"]):
        return s,False
    r=s.get("recovery") or {}
    if r.get("last"):
        last=feed.parse(r["last"])
        dt=(t-last).total_seconds()
        if dt<=0:
            if (now-last).total_seconds()>MAX_INTERVAL:
                s["recovery"]={"state":"waiting_for_healthy_quotes","count":0}
            return s,False
        if dt>MAX_INTERVAL:r={}
    first=r.get("first",t.isoformat())
    count=r.get("count",0)+1
    s["recovery"]={"state":"observing","first":first,"last":t.isoformat(),"count":count}
    if count>=MIN_QUOTES and (t-feed.parse(first)).total_seconds()>=MIN_SPAN:
        s["recovered_gap_id"]=latest["event_id"]
        s["pause_reason"]=None
        s["recovery"]={**s["recovery"],"state":"resumed","at":now.isoformat(),
                       "unknown_outcome_preserved":True}
        return s,True
    return s,False
