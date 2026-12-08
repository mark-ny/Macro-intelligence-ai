from app.services.learning_health_service import summarize,cohort_state,digest

def test_loss_drift_excludes_unresolved():
    rows=[{"result":"LOSS","signal_type":"FVG"}]*30+[{"result":"WIN"}]*30+[{"result":None}]
    result=summarize(rows)
    assert result["sample"]==60 and result["win_rate"]==.5
    assert result["drift"]=="review" and result["loss_patterns"]=={"FVG":30}

def test_empty_and_frozen():
    assert summarize([])["win_rate"] is None
    assert summarize([])["drift"]=="insufficient_evidence"
    assert cohort_state({"forward":None})=="collecting_forward"
    assert cohort_state({"forward":{"status":"no_demonstrated_edge"}})=="no_demonstrated_edge"
    assert "research only" in digest({"assets":[]})


def test_strategy_review_does_not_use_small_sample():
    from app.services.learning_health_service import strategy_comparison
    assert all(r["state"]=="collecting_evidence" for r in strategy_comparison([]))
