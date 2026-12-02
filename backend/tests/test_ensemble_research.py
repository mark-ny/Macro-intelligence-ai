from app.services.ensemble_research_service import weighted,consensus,drift,dynamic_weights,compare_models,price_regime
def test_missing_factors_not_bullish():
    r=weighted({"daily":1},{"daily":1,"macro":3})
    assert r["coverage"]==.25 and r["decision"]=="neutral"
def test_votes_and_guard():
    assert consensus({"macro":"long","momentum":"long","calibrated":None},"trending_up","risk_on","stable")["decision"]=="long"
    assert consensus({"macro":"long","momentum":"long","calibrated":"short"},"trending_up","risk_on","stable")["decision"]=="neutral"
    assert consensus({"macro":"long","momentum":"long"},"volatile","risk_on","stable")["decision"]=="neutral"
    assert consensus({"macro":"long","momentum":"long"},"trending_up","risk_on","deteriorating")["decision"]=="neutral"
def test_unknown_and_regime_weights():
    assert price_regime([100])=="unknown"
    assert dynamic_weights("NQ","trending_up","risk_on")["daily"]>dynamic_weights("NQ","ranging","mixed")["daily"]
    assert drift([])["status"]=="insufficient_evidence"
    assert compare_models({"a":[],"b":[]})["common_windows"]==0
