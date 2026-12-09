from datetime import date,timedelta
import numpy as np
from app.services import gold_pooled_learning as g

def test_pooled_training_causal():
    bars=[]
    for i in range(180):
        p=100+i*.1
        bars.append({"datetime":(date(2025,1,1)+timedelta(days=i)).isoformat(),"open":p,"high":p+1,"low":p-1,"close":p})
    p,s=g.features(bars)
    q,v=g.fit_one(p,s,120,1701)
    assert q.shape==(3,3,2,3,3) and v.shape==q.shape
    assert np.isfinite(q).all() and v.sum()>0
    modified=p.copy();modified[120:]*=2
    q2,v2=g.fit_one(modified,s,120,1701)
    assert np.array_equal(q,q2) and np.array_equal(v,v2)
    assert g.choose(q,np.zeros_like(v),s[100],0)==0
