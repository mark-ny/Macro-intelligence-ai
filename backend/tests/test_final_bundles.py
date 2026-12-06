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


def test_cross_asset_completed_contiguous_overlap():
    from app.services import cross_asset_confirmation as ca
    bars=[{"datetime":(T-timedelta(minutes=15*(45-i))).isoformat(),"close":100+i*i*.01} for i in range(45)]
    result=ca.compare(bars,bars,T)
    assert result["matched_intervals"]==44 and abs(result["pearson_return_correlation"]-1)<1e-10
    assert result["automatic_signal_confirmation"] is False
    assert ca.compare(bars,bars[:5],T)["state"]=="insufficient_overlap"

def test_entry_delay_invalidates_pre_entry_touch():
    from app.services import gold_broker_learning as engine
    rule={**engine.GRID[0],"entry_delay_bars":1}
    bars=[{"datetime":(T+timedelta(minutes=15*i)).isoformat(),"open":100,"high":100.2,"low":99.8,"close":100,"spread":None} for i in range(20)]
    bars[1]["low"]=90
    p={"model":rule["model"],"side":1,"entry":100,"stop":98,"target":120}
    out=engine.simulate(bars,{0:[p]},rule,0,len(bars))
    assert out["trades"]==0 and out["loss_and_exit_reasons"]["pre_entry_invalidation"]==1

def test_durable_lease_survives_new_client_and_blocks_stale_finalizer(monkeypatch):
    from types import SimpleNamespace
    from app.services import durable_broker_recovery as durable
    stored=[]
    class Query:
        def __init__(self,kind,values=None):self.kind=kind;self.values=values;self.filters={}
        def eq(self,k,v):self.filters[k]=v;return self
        def limit(self,_):return self
        def execute(self):
            rows=[r for r in stored if all(r.get(k)==v for k,v in self.filters.items())]
            if self.kind=="select":return SimpleNamespace(data=[dict(r) for r in rows])
            if self.kind=="insert":
                if stored:return SimpleNamespace(data=[])
                stored.append(dict(self.values));return SimpleNamespace(data=[dict(stored[0])])
            for row in rows:row.update(self.values)
            return SimpleNamespace(data=[dict(r) for r in rows])
    class Table:
        def select(self,_):return Query("select")
        def upsert(self,values,**_):return Query("insert",values)
        def update(self,values):return Query("update",values)
    monkeypatch.setattr(durable,"identity",lambda:("d","gold"))
    monkeypatch.setattr(durable,"get_supabase",lambda:SimpleNamespace(table=lambda _:Table()))
    first=durable.claim(T);assert first["claimed"]
    assert durable.claim(T+timedelta(seconds=1))["claimed"] is False
    durable.finish(first["token"],"operator_action_required",3600,T)
    assert durable.claim(T+timedelta(minutes=10))["claimed"] is False
    second=durable.claim(T+timedelta(hours=2));assert second["claimed"]
    import pytest
    with pytest.raises(durable.feed.FeedError,match="RecoveryLeaseLost"):
        durable.finish(first["token"],"connected",0,T+timedelta(hours=2))
