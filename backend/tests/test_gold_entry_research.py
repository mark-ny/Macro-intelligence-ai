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
