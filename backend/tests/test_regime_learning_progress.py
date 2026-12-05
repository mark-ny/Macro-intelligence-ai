from datetime import datetime,timedelta,timezone
import pytest
from app.services import regime_strategy as strategy,signal_context_evidence as context,native_learning_progress as progress
from app.services import gold_broker_learning as engine,gold_signal_validation as validation

T=datetime(2026,1,5,16,tzinfo=timezone.utc)

def test_regime_rules_frozen_on_development_not_reselected_forward(monkeypatch):
    bars=[{}]*300
    data=(None,None,[(2,2,2,i%2) for i in range(300)],[1]*300)
    events={i:[{"model":"example"}] for i in range(300)}
    rule=engine.GRID[0];calls=[]
    def evolve(bars,events,end):
        calls.append(end)
        assert all(i%2==next(iter(events))%2 for i in events)
        return {"selected":rule,"state":"candidate_frozen_for_review","leaders":[]}
    def simulate(bars,events,rule,start,end):
        return {"trades":12,"unresolved":0,"net_sum_pct":2. if rule==engine.GRID[0] else 1.}
    monkeypatch.setattr(engine,"evolve_rules",evolve)
    monkeypatch.setattr(engine,"simulate",simulate)
    artifact,report=strategy.fit(bars,events,data,210)
    assert calls==[210,210]
    assert set(artifact["rules"])==set(strategy.REGIMES)
    out=strategy.forward(artifact,bars,events,data,engine.GRID[1],210,300)
    assert calls==[210,210]
    assert all(x["state"]=="review_only" for x in out["regimes"].values())
    assert not out["automatic_promotion"]
    artifact["rules"]["aligned_normal"]=engine.GRID[2]
    with pytest.raises(ValueError,match="Invalid regime strategy artifact"):
        strategy.forward(artifact,bars,events,data,engine.GRID[1],210,300)

def test_gold_regime_evidence_keeps_unknowns_and_separate_policies():
    stats=validation.empty("one")
    event={"policy_id":"one","entry_regime":"aligned_normal","reason":"target","pnl":100.,"risk_usd":50.,"closed_at":T.isoformat()}
    for _ in range(20):stats=validation.record(stats,"closed",event)
    report=validation.evidence(stats,T)
    assert report["regimes"]["aligned_normal"]["eligible"]
    assert not report["regimes"]["aligned_volatile"]["eligible"]
    assert not report["alert_eligible"] # context cannot override the global gate
    assert not validation.evidence(stats,T+timedelta(days=15))["regimes"]["aligned_normal"]["eligible"]
    assert validation.record(stats,"closed",{**event,"policy_id":"two"})==stats
    stats=validation.record(stats,"coverage_unknown",{**event,"reason":"quote_coverage_gap","pnl":None})
    assert stats["regime_evidence"]["aligned_normal"]["unknown"]==1

def test_nasdaq_context_requires_prior_resolved_tagged_outcomes():
    row={"frozen_at":(T-timedelta(hours=2)).isoformat(),"evaluated_at":(T-timedelta(hours=1)).isoformat(),
         "artifact":{"signal":{"entry_regime":"aligned_volatile"}},"forward":{"target_win":True,"unknown":False,"net_r":1.5,"reason":"target"}}
    later={**row,"evaluated_at":(T+timedelta(seconds=1)).isoformat()}
    legacy={**row,"artifact":{"signal":{}}}
    counts=context.nasdaq_buckets([row,later,legacy],T)
    assert counts["aligned_volatile"]["n"]==1 and counts["aligned_normal"]["n"]==0
    assert not context.assess(counts["aligned_volatile"],T)["eligible"]

def test_dashboard_never_serializes_raw_artifact():
    row={"id":"x","artifact":{"q":[999],"password":"fixture"},"historical":{"learning_audit":{"replay_training_updates":12,"replay_nonzero_weights":5}},"forward":None}
    report=progress.summarize([row],{},"Gold")
    assert report["history"][0]["updates"]==12
    assert "fixture" not in str(report) and "999" not in str(report)
    assert not report["validation"]["global_gate"]

def test_learning_progress_requires_admin():
    from fastapi.testclient import TestClient
    from app.main import app
    response=TestClient(app).get("/api/broker-data/admin/learning-progress?provider=marginpad")
    assert response.status_code==401 and response.headers["cache-control"]=="no-store"
