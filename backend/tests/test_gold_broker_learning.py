from datetime import datetime,timezone,timedelta
import numpy as np
from app.services.gold_broker_learning import features,cost,evaluate,qfit,GRID,SHAPE
T=datetime(2026,1,5,tzinfo=timezone.utc)
def bars(n,minutes):
    return [{"datetime":(T+i*timedelta(minutes=minutes)).isoformat(),"open":100+i*.02,"high":101+i*.02,"low":99+i*.02,"close":100+i*.02,"spread":None} for i in range(n)]
def test_native_frames_and_causal_prefix():
    a={"M15":bars(200,15),"H1":bars(50,60),"H4":bars(13,240)}
    b={**a,"H1":[dict(x) for x in a["H1"]]}
    for x in b["H1"][40:]:x["close"]*=2
    f=features(a);g=features(b)
    assert f[2][:160]==g[2][:160] and f[3][:160]==g[3][:160]
    assert np.array_equal(qfit(f,a["M15"],160),qfit(g,a["M15"],160))
def test_spread_and_gap():
    assert cost({"spread":None,"close":100})==.05
    assert cost({"spread":.2,"close":100})>.2
    t=[T,T+timedelta(minutes=15),T+timedelta(minutes=60),T+timedelta(minutes=75)]
    state=(2,2,2,0);q=np.zeros(SHAPE);q[state+(1,2)]=1;q[state+(2,2)]=1
    r=evaluate((np.array([100.,100.,90.,90.]),t,[state]*4,[1]*4),bars(4,15),q,0,4)
    assert r["gap_exposure_steps"]==1 and r["candidate_mean_pct"]<0
    assert len(GRID)==24

def test_replay_challenger_prefix_determinism_and_bounds():
    from app.services.gold_broker_learning import replay_fit
    a={"M15":bars(200,15),"H1":bars(50,60),"H4":bars(13,240)}
    b={**a,"M15":[dict(x) for x in a["M15"]]}
    for x in b["M15"][160:]:
        for k in ("open","high","low","close"):x[k]*=2
    qa,meta=replay_fit(features(a),a["M15"],160)
    qb,other=replay_fit(features(b),b["M15"],160)
    assert np.array_equal(qa,qb) and meta==other
    assert qa.shape==SHAPE and np.isfinite(qa).all()
    assert meta["training_bars"]==160 and meta["memory_limit"]==512
    assert 0<=meta["negative_buffer_count"]<=256
    assert meta["training_updates"]>0

def test_replay_challenger_never_auto_promotes():
    from app.services.gold_broker_learning import challenger_comparison
    a={"M15":bars(200,15),"H1":bars(50,60),"H4":bars(13,240)}
    d=features(a)
    q=np.zeros(SHAPE)
    incumbent=evaluate(d,a["M15"],q,100,200)
    r=challenger_comparison(d,a["M15"],q,incumbent,100,200,{})
    assert r["automatic_promotion"] is False
    assert r["comparison"]=="no_demonstrated_improvement"
