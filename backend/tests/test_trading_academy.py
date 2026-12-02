from app.services.trading_academy_service import curriculum,train_experiment
from app.services import trading_academy_service as a
def test_curriculum_never_awards_future_levels():
    stages=curriculum(None,{},None,0)
    assert len(stages)==10 and stages[0]["status"]=="in_progress"
    assert all(s["status"]=="locked" for s in stages[1:])
def test_holdout_not_used_to_select(monkeypatch):
    from datetime import date,timedelta
    bars=[{"datetime":(date(2020,1,1)+timedelta(days=i)).isoformat(),"open":100,"high":101,"low":99,"close":100} for i in range(800)]
    calls=[]
    def fake(b,first,last,strategy,**kwargs):
        calls.append((len(b),first,last,strategy))
        return {"trades":[],"equity":10000,"cancelled":0,"signals":0,"unresolved":0}
    monkeypatch.setattr(a,"simulate",fake)
    r=train_experiment(bars)
    assert len(calls)==3 and all(c[0]==560 for c in calls)
    assert r["selected_strategy"] is None and r["holdout"] is None
