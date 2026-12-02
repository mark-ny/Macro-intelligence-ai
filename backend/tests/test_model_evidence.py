from app.services.model_evidence_service import evidence

def row(i,generated,entry,exit):
    return {"id":str(i),"generated_at":generated+"T00:00:00Z","entry_date":entry,"exit_date":exit,
            "evaluated_at":exit+"T23:00:00Z","decision":"long","baseline_decision":"neutral","pnl_pct":1,"baseline_pnl_pct":0}

def test_nonoverlapping_costed_forecasts():
    a=row(1,"2026-01-01","2026-01-02","2026-01-09")
    b=row(2,"2026-01-02","2026-01-03","2026-01-10")
    c=row(3,"2026-01-09","2026-01-10","2026-01-17")
    r=evidence([b,c,a])
    assert r["matured"]==3 and r["non_overlapping"]==2
    assert r["candidate_mean_net_pct"]==0.9 and r["status"]=="collecting_evidence"
    assert r["automatic_promotion"] is False

def test_empty_never_claims_success():
    assert evidence([])["candidate_mean_net_pct"] is None
    assert evidence([])["status"]=="collecting_evidence"
