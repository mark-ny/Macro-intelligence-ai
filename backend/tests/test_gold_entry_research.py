from datetime import datetime,timedelta,timezone
from app.services import gold_entry_research as g

def bars(n=50):
    start=datetime(2026,1,5,tzinfo=timezone.utc)
    return [{"datetime":(start+timedelta(minutes=15*i)).isoformat(),"open":100.,"high":104.,"low":99.,"close":102.,"spread":None} for i in range(n)]

def setup():
    return {"model":"ote","side":1,"session":"london","regime":"normal","alignment":"support","range_zone":"discount","rr":2,"entry":100.,"stop":98.,"target":104.}

def test_open_and_retrace_costs():
    b=bars();p=setup()
    a=g.simulate(b,0,p,len(b),"open");s=g.simulate(b,0,p,len(b),"open",2)
    assert a["reason"]=="target" and a["net"]>s["net"]
    r=g.simulate(b,0,p,len(b),"retrace")
    assert r["last"]>=2 and r["reason"]=="target"
    assert a["spread_known"]==0 and a["spread_total"]==2

def test_gap_and_sparse_context():
    b=bars();p=setup();b[1]["datetime"]=b[2]["datetime"]
    assert g.simulate(b,0,p,len(b),"open")["reason"]=="coverage_unknown"
    assert g.pick([p],{},0) is None
    assert g.pick([p],{},0,True) is not None
    assert g.spread_audit({"M15":b})["M15"]["missing"]==len(b)

def test_positive_local_context_can_overcome_weak_root():
    p=setup();k=g.keys(p,"open")
    t={k[0]:{"n":20,"r":-1},k[1]:{"n":10,"r":4}}
    assert g.score(p,"open",t)>0 and g.pick([p],t,0)[1]=="open"

def test_preserve_exact_spread_only():
    from app.services import tickerall_service as feed
    a="2026-01-05T00:00:00+00:00";b="2026-01-05T00:15:00+00:00"
    known={feed.parse(a):.2}
    rows=feed.preserve_spreads([{"bar_start":a,"spread":None},{"bar_start":b,"spread":None},{"bar_start":a,"spread":.3}],known)
    assert [x["spread"] for x in rows]==[.2,None,.3]

def test_stress_preserves_entry_sample():
    b=bars();p=setup();p["target"]=102.85
    a=g.simulate(b,0,p,len(b),"open",1)
    s=g.simulate(b,0,p,len(b),"open",2)
    assert a["reason"]==s["reason"]=="target" and s["net"]<a["net"]

def test_explain_abstention_without_hindsight():
    p=setup()
    k=g.keys(p,"open")
    assert g.explain_abstention([p],{},0)=="insufficient_model_examples"
    root={k[0]:{"n":20,"r":3}}
    assert g.explain_abstention([p],root,0)=="insufficient_context_examples"
    weak={**root,k[1]:{"n":10,"r":-20}}
    assert g.explain_abstention([p],weak,0)=="no_positive_contextual_edge"
    marginal={**root,k[1]:{"n":10,"r":1}}
    assert g.explain_abstention([p],marginal,.5)=="below_reward_threshold"
    b=bars()
    result=g.evaluate(b,{i:[p] for i in (1,2,3)}, {},1,30,0)
    assert result["abstained_setup_bars"]==3
    assert result["abstention_reasons"]=={"insufficient_model_examples":3}

def test_research_qualification_requires_measured_native_spreads(monkeypatch):
    observed={"count":0}
    def simulated(_bars,_items,_tables,_start,_end,_threshold,explore=False,cost_factor=1.):
        return {"trades":40,"unknown":0,"net_pct":-3 if explore else 7,
                "drawdown_pct":2,"profit_factor":2,"spread_observed_fills":observed["count"],
                "spread_total_fills":80}
    monkeypatch.setattr(g,"evaluate",simulated)
    missing=g.compare([],{}, {},0,0,0,True)
    assert missing["status"]=="no_demonstrated_edge"
    assert missing["execution_evidence"]["fallback_fills"]==80
    assert missing["automatic_promotion"] is False
    observed["count"]=80
    measured=g.compare([],{}, {},0,0,0,True)
    assert measured["status"]=="review_required"
    assert measured["automatic_promotion"] is False

def test_spread_evidence_rejects_invalid_values():
    assert not g.observed_spread({"spread":None,"close":100.})
    assert not g.observed_spread({"spread":float("nan"),"close":100.})
    assert not g.observed_spread({"spread":-1.,"close":100.})
    assert g.observed_spread({"spread":.2,"close":100.})
