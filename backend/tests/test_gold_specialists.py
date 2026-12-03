from datetime import datetime,timezone,timedelta
from app.services import gold_specialists as s,gold_signal_validation as v

T=datetime(2026,1,5,tzinfo=timezone.utc)
def row(i,win=True,rr=2.5,kind="closed"):
    t=T+timedelta(hours=2*i)
    return {"event_id":str(i),"event_at":t.isoformat(),"kind":kind,"payload":{
        "id":str(i),"policy_id":"cohort:replay","model":"turtle_soup","side":1,"entry_regime":"aligned_normal",
        "opened_at":(t-timedelta(minutes=5)).isoformat(),"closed_at":t.isoformat(),"reason":"target" if win else "stop",
        "pnl":20 if win else -10,"risk_usd":10,"net_rr":rr}}
def test_specialist_training_and_holdout_no_future_leakage():
    rows=[row(i,win=i%10!=0) for i in range(100)]
    cutoff=T+timedelta(days=10)
    a=s.fit(rows,cutoff)
    b=s.fit(rows+[row(1000,False)],cutoff)
    assert a==b and a["state"]=="screened"
    assert a["training_examples"]==70 and a["holdout"]["samples"]==30
    assert a["holdout"]["brier"]<.25
    candidate=rows[0]["payload"]
    ranked=s.rank([candidate],a)
    assert len(ranked)==1 and len(ranked[0]["specialist_votes"])==5
    assert 0<ranked[0]["specialist_score"]<1
def test_sparse_and_bad_contexts_abstain():
    rows=[row(i,False) for i in range(100)]
    a=s.fit(rows,T+timedelta(days=10))
    assert not s.rank([rows[0]["payload"]],a)
    assert s.fit(rows[:10],T+timedelta(days=10))["state"]=="collecting"
    assert s.context({**rows[0]["payload"],"net_rr":1.4}) is None
def test_duplicate_unknown_and_overlapping_holdout():
    rows=[row(i) for i in range(100)]
    rows[70]["payload"]["opened_at"]=rows[69]["payload"]["opened_at"]
    rows[71]["kind"]="coverage_unknown"
    a=s.fit(rows+[rows[0]],T+timedelta(days=10))
    assert a["examples"]==100 and a["holdout"]["samples"]==29
    assert a["holdout"]["bins"][0]["observed"]<1
def test_specialist_requires_prospective_brier_sample():
    policy="cohort:replay-specialist-v1";stats=v.empty(policy)
    for i in range(100):
        event={**row(i)["payload"],"policy_id":policy,"closed_at":(T+timedelta(days=i//5)).isoformat()}
        stats=v.record(stats,"closed",event)
    assert not v.evidence(stats)["alert_eligible"]
    stats=v.empty(policy)
    for i in range(100):
        event={**row(i)["payload"],"policy_id":policy,"closed_at":(T+timedelta(days=i//5)).isoformat(),"specialist_score":.9}
        stats=v.record(stats,"closed",event)
    report=v.evidence(stats)
    assert report["alert_eligible"] and report["calibration"]["samples"]==100
    assert report["calibration"]["brier"]<.02
