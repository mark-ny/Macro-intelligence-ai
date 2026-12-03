from datetime import datetime,timezone,timedelta
from app.services import gold_broker_paper as p
from app.services.gold_broker_radar import qualify
T=datetime(2026,1,5,12,tzinfo=timezone.utc)
def q(t,bid=100,ask=100.1):return {"timestamp":t.isoformat(),"bid":bid,"ask":ask,"fresh":True}
def candidate():
    return {"side":1,"entry":100,"stop":98,"target":105,"model":"turtle_soup","confirmed_at":T.isoformat(),"expires_at":(T+timedelta(seconds=20)).isoformat()}
def test_paper_pause_dedup_and_gap(monkeypatch):
    monkeypatch.setattr(p.learning,"symbol",lambda:"XAUUSDm")
    state=p.initial();state["day"]=T.date().isoformat()
    s,paused,event=p.advance(state,True,q(T),candidate(),T)
    assert event is None and not s["active"]
    s,paused,event=p.advance(state,False,q(T),candidate(),T)
    assert event[1]=="opened" and s["active"]["entry"]==100.1
    assert s["active"]["risk_usd"]<=50 and s["active"]["units"]*100.1<=1000
    later=T+timedelta(seconds=46)
    s,paused,event=p.advance(s,False,q(later),None,later)
    assert paused and event[1]=="coverage_unknown" and event[2]["pnl"] is None and s["equity"]==10000
    s,_,event=p.advance(s,False,q(T),candidate(),T)
    assert event is None
def test_bid_ask_stop_and_spread(monkeypatch):
    monkeypatch.setattr(p.learning,"symbol",lambda:"XAUUSDm")
    state=p.initial();state["day"]=T.date().isoformat()
    s,_,_=p.advance(state,False,q(T),candidate(),T)
    t=T+timedelta(seconds=10)
    s,_,event=p.advance(s,False,q(t,97.9,98),None,t)
    assert event[2]["reason"]=="stop" and event[2]["pnl"]<0 and s["equity"]<10000
    assert qualify(candidate(),q(T,100,101),T) is None
