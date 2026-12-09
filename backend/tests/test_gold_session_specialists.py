from datetime import datetime,timedelta,timezone
from app.services import gold_session_specialists as g

def bars(n=30):
    start=datetime(2026,1,5,tzinfo=timezone.utc)
    return [{"datetime":(start+timedelta(minutes=15*i)).isoformat(),"open":100.,"high":102.,"low":99.,"close":101.,"spread":None} for i in range(n)]

def setup():
    return {"model":"ote","side":1,"session":"london","regime":"normal","alignment":"support","range_zone":"discount","rr":2,"stop":98.,"target":102.,"native_gate":1}

def test_no_future_frame_and_missing():
    b=bars();frames={"M15":b,"M30":[{**b[i],"datetime":b[i]["datetime"]} for i in (0,2,4,6)]}
    ctx,cov=g.frame_context(frames)
    assert ctx[0]["M30"] is None and ctx[5]["M30"] is not None
    assert ctx[5]["W1"] is None and cov["M30"]>0

def test_trade_gap_and_costs():
    b=bars();p=setup()
    a=g.outcome(b,0,p,len(b));z=g.outcome(b,0,p,len(b),2)
    assert a["reason"]=="target" and z["net"]<a["net"]
    b[1]["datetime"]=b[2]["datetime"]
    assert g.outcome(b,0,p,len(b))["reason"]=="coverage_unknown"

def test_development_only_and_abstention():
    b=bars(100);p=setup();events={i:[p] for i in range(0,90,2)}
    t,a=g.learn(b,events,0,60)
    assert a["examples"]>8 and g.score(p,t)>0
    assert g.policy([p],{}) is None
    c=g.compare(b,events,t,60,100)
    assert not c["automatic_promotion"]
    assert c["candidate"]["trades"]>0

def test_intermarket_never_backdates():
    at=datetime(2026,1,5,12,tzinfo=timezone.utc)
    row={"frozen_at":(at+timedelta(hours=1)).isoformat(),"artifact":{"values":{"DTWEXBGS":{"change":1},"DFII10":{"change":1}}}}
    assert g.intermarket_at(at,[row]) is None
    assert g.intermarket_at(at+timedelta(hours=2),[row])=="gold_headwind"
    assert g.intermarket_at(at+timedelta(days=4),[row]) is None
