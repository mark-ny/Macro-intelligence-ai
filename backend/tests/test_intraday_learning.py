from datetime import datetime,timezone,timedelta
import numpy as np
from app.services.intraday_learning_service import features,train,GRID,simulate
T=datetime(2026,1,5,tzinfo=timezone.utc)
def bars(n):
    return [{"datetime":(T+i*timedelta(minutes=15)).isoformat(),"open":100+i*.01,"high":101+i*.01,"low":99+i*.01,"close":100+i*.01} for i in range(n)]
def test_future_prices_cannot_change_prefix_features_or_training():
    a=bars(150);b=bars(150)
    for x in b[120:]:
        for k in ("open","high","low","close"):x[k]*=2
    x=features(a);y=features(b)
    assert x[2][:120]==y[2][:120] and x[3][:120]==y[3][:120]
    assert np.array_equal(train(x,120),train(y,120))
def test_grid_and_no_fabricated_signals():
    assert len(GRID)==48
    assert simulate(bars(100),{},GRID[0],25,100)["trades"]==0

def test_exposed_gap_is_charged_and_flagged():
    from app.services.intraday_learning_service import evaluate,SHAPE
    q=np.zeros(SHAPE);state=(2,2,2,0);q[state+(1,2)]=1;q[state+(2,2)]=1
    t=[T,T+timedelta(minutes=15),T+timedelta(minutes=60),T+timedelta(minutes=75)]
    d=(np.array([100.,100.,90.,90.]),t,[state]*4,[1]*4)
    r=evaluate(d,q,0,4)
    assert r["gap_exposure_steps"]==1
    assert r["candidate_mean_pct"]<0 and r["loss_reasons"]["gap_exposure"]==1
