from datetime import datetime,timedelta,timezone
from app.services import contextual_forecast as cf,nasdaq_policy_governance as gov,provider_continuity as pc
T=datetime(2026,12,5,12,tzinfo=timezone.utc)

def test_context_forecast_only_prior_same_context():
    s={"entry_regime":"aligned_normal","direction":"long"}
    rows=[]
    for i in range(25):
        frozen=T-timedelta(days=i+2)
        rows.append({"frozen_at":frozen.isoformat(),"evaluated_at":(frozen+timedelta(days=1)).isoformat(),"artifact":{"signal":s},"forward":{"target_win":True}})
    rows.append({**rows[0],"evaluated_at":T.isoformat()})
    rows.append({**rows[0],"artifact":{"signal":{**s,"direction":"short"}}})
    p=cf.forecast(rows,s,T)
    assert p["training_attempts"]==25 and p["probability"]==27/29
    assert cf.forecast(rows,{**s,"direction":"short"},T) is None

def test_autonomous_policy_only_after_mature_failure_and_independent_qualification():
    good={"eligible":True,"pending":0,"regimes":{k:{"eligible":True} for k in ("aligned_normal","aligned_volatile")}}
    failed={"eligible":False,"pending":0,"attempts":100,"distinct_days":20}
    assert gov.choose("a","b",None,failed,good,None)==("b","promote_after_deterioration")
    assert gov.choose("b","c","a",failed,good,good)==("a","rollback")
    assert gov.choose("a","b",None,{**failed,"pending":1},good,None) is None
    assert gov.choose("a","b",None,{**failed,"attempts":99},good,None) is None
    assert gov.choose("a","b",None,failed,{**good,"regimes":{}},None) is None
    assert gov.choose("a","b",None,{**failed,"eligible":True},good,None) is None

def test_gold_daily_discrepancy_display_only():
    date=(T-timedelta(days=4)).date().isoformat()
    bar={"datetime":date+"T00:00:00+00:00","close":2015}
    spot={"state":"daily_reference","date":date,"close":2000}
    result=pc.daily_discrepancy([bar],spot,T)
    assert result["state"]=="review_difference" and result["display_only"] and not result["equivalent_feed_verified"]
    assert pc.daily_discrepancy([bar,bar],spot,T)["state"]=="no_unambiguous_completed_date_match"
