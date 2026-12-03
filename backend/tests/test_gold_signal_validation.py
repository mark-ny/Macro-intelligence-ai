from datetime import datetime,timezone,timedelta
import numpy as np
from app.services import gold_signal_validation as v
from app.services import gold_broker_paper as paper
from app.services.intraday_learning_service import SHAPE

T=datetime(2026,1,5,12,tzinfo=timezone.utc)
POLICY="cohort:replay"
def outcome(i,reason="target",pnl=15,kind="closed",policy=POLICY):
    return {"policy_id":policy,"closed_at":(T+timedelta(days=i//5)).isoformat(),"reason":reason,"pnl":pnl,"risk_usd":10}

def test_no_small_sample_or_fake_confidence_pass():
    s=v.empty(POLICY)
    assert v.evidence(s)["observed_win_rate"] is None
    for i in range(10):s=v.record(s,"closed",outcome(i))
    assert not v.evidence(s)["alert_eligible"]
    for i in range(10,100):s=v.record(s,"closed",outcome(i))
    assert v.evidence(s)["alert_eligible"]
    assert v.evidence(s)["wilson_lower"]<1

def test_80_percent_observed_is_not_enough_and_unknown_counts():
    s=v.empty(POLICY)
    for i in range(100):
        s=v.record(s,"closed" if i<95 else "coverage_unknown",
            outcome(i,"target" if i<80 else "time_exit",15 if i<80 else -10 if i<95 else None))
    e=v.evidence(s)
    assert e["observed_win_rate"]==.8 and e["unknown"]==5 and e["outcomes"]==100
    assert not e["alert_eligible"]
    assert v.record(s,"closed",outcome(101,policy="different"))==s

def test_frozen_q_vote_can_abstain_even_with_technical_candidate():
    state=(2,2,2,0);features=(None,None,[state],[1])
    p={"side":1,"model":"turtle_soup"};q=np.zeros(SHAPE)
    selected,e=v.qualify_model([p],features,{},(POLICY,q))
    assert not selected and not e["alert_eligible"]
    q[state+(1,2)]=1
    selected,e=v.qualify_model([p],features,{},(POLICY,q))
    assert selected[0]["policy_id"]==POLICY and not selected[0]["accuracy_gate"]
    assert not v.qualify_model([p],features,{},None)[0]

def test_paper_model_id_persists_and_outcome_counted_once(monkeypatch):
    monkeypatch.setattr(paper.learning,"symbol",lambda:"XAUUSDm")
    s=paper.initial();s["day"]=T.date().isoformat()
    def quote(t,bid,ask):return {"timestamp":t.isoformat(),"bid":bid,"ask":ask,"fresh":True}
    p={"side":1,"stop":98,"target":105,"model":"test","confirmed_at":T.isoformat(),
       "expires_at":(T+timedelta(seconds=20)).isoformat(),"policy_id":POLICY}
    s,paused,event=paper.advance(s,False,quote(T,100,100.1),p,T)
    assert event[2]["policy_id"]==POLICY and not event[2]["accuracy_gate"]
    t=T+timedelta(seconds=10)
    s,paused,event=paper.advance(s,False,quote(t,105.1,105.2),None,t)
    assert event[1]=="closed" and s["validation"]["target_wins"]==1
    assert s["validation"]["outcomes"]==1
    s,_,_=paper.advance(s,False,quote(t,105.1,105.2),None,t)
    assert s["validation"]["outcomes"]==1

def test_rotation_admin_only():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/api/broker-data/admin/validation/rotate",json={"expected_revision":0}).status_code==401

def test_recent_deterioration_blocks_even_strong_lifetime_evidence():
    s=v.empty(POLICY)
    for i in range(200):s=v.record(s,"closed",outcome(i))
    assert v.evidence(s)["alert_eligible"]
    for i in range(200,208):s=v.record(s,"closed",outcome(i,"stop",-10))
    result=v.evidence(s)
    assert result["observed_win_rate"]>.95
    assert result["wilson_lower"]>.8
    assert not result["alert_eligible"]
    assert result["drift_state"]=="recent_performance_below_gate"
