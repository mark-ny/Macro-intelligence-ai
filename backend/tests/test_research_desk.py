from app.services.research_desk_service import synthesize
def test_macro_does_not_make_a_direction():
    workspace={"asset":"NQ","as_of":"2026-12-01","primary_bias":"neutral","setup":{"eligible":False,"grade":"unconfirmed","score":0,"checks":{"confirmed_primary":False},"direction":"neutral"},"targets":[],"smt":{"state":"insufficient_data"}}
    primary={"decision":"neutral","contributing_factors":{"model_version":"price-action-first-v1","observation_date":"2026-12-01","macro_context":{"headline":"bullish"}}}
    report=synthesize(workspace,primary,{})
    assert report["bias"]=="neutral"
    assert len(report["specialists"])==8
