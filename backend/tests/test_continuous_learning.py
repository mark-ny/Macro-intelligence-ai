from datetime import date,timedelta
import numpy as np
from app.services.continuous_learning_service import features,train,evaluate,choose,forward_sample,SHAPE,FORWARD_BARS
def bars(n):
    return [{"datetime":(date(2020,1,1)+timedelta(days=i)).isoformat(),"open":100+i*.02,"high":101+i*.02,"low":99+i*.02,"close":100+i*.02} for i in range(n)]
def test_structure_masks_actions_and_flat_ties():
    q=np.ones(SHAPE);state=(1,1,1,0,0)
    assert choose(q,state,0,1)==0
    q[state+(1,0)]=100
    assert choose(q,state,0,1)==0
    assert choose(q,state,0,0)==0
def test_prefix_features_and_fit_invariant_to_future():
    a=bars(240);b=bars(240)
    for row in b[220:]:
        for k in ("open","high","low","close"):row[k]*=5
    pa,sa,ga=features(a);pb,sb,gb=features(b)
    assert sa[:220]==sb[:220] and ga[:220]==gb[:220]
    assert np.array_equal(train(pa,sa,ga,220),train(pb,sb,gb,220))
def test_forward_uses_strict_post_freeze_dates():
    b=bars(230);art={"context":b[:180],"trained_through":b[179]["datetime"],"q":np.zeros(SHAPE).tolist()}
    freeze=b[181]["datetime"]+"T23:00:00Z"
    assert forward_sample(art,b[:182+FORWARD_BARS-1],freeze) is None
    r=forward_sample(art,b,freeze)
    assert r["start"]==b[182]["datetime"] and r["end"]==b[182+FORWARD_BARS-1]["datetime"]
    assert r["steps"]==30 and r["candidate_mean_pct"]==0
