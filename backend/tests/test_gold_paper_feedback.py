from datetime import datetime,timezone,timedelta
from app.services import gold_paper_feedback as f
T=datetime(2026,1,5,12,tzinfo=timezone.utc)
def row(i,win=True,regime="aligned_normal",kind="closed"):
    t=T+timedelta(minutes=i*15)
    return {"event_id":str(i),"event_at":t.isoformat(),"kind":kind,"payload":{
        "id":str(i),"policy_id":"cohort:replay","model":"turtle_soup","side":1,
        "entry_regime":regime,"opened_at":(t-timedelta(minutes=5)).isoformat(),
        "closed_at":t.isoformat(),"reason":"target" if win else "stop","pnl":15 if win else -10,"risk_usd":10}}
def test_feedback_frozen_prefix_and_regime_isolation():
    rows=[row(i,win=i>=10,regime="aligned_normal" if i<10 else "aligned_volatile") for i in range(20)]
    cutoff=T+timedelta(hours=5)
    model=f.fit(rows,cutoff)
    assert model["state"]=="trained" and model["examples"]==20
    assert f.fit(rows+[row(200)],cutoff)==model
    assert f.score("turtle_soup",1,"aligned_normal",model)["decision"]=="avoid_observed_weak_context"
    assert f.score("turtle_soup",1,"aligned_volatile",model)["decision"]=="prefer_observed_context"
    assert f.score("turtle_soup",-1,"aligned_normal",model)["score"] is None
    candidate={"model":"turtle_soup","side":1,"net_rr":2}
    assert not f.rank([candidate],"aligned_normal",model)
    assert f.rank([candidate],"aligned_volatile",model)[0]["entry_regime"]=="aligned_volatile"
def test_no_fabricated_outcomes_or_duplicate_training():
    a=row(1)
    b=row(2,kind="coverage_unknown")
    c=row(3);c["payload"]["reason"]="admin_pause"
    d=row(4);d["payload"].pop("entry_regime")
    assert f.fit([a,a,b,c,d],T+timedelta(hours=5))["examples"]==1
def test_regimes():
    assert f.regime((2,2,2,1),1)=="aligned_volatile"
    assert f.regime((1,1,1,0),0)=="range"
    assert f.regime((2,1,0,0),0)=="mixed"
