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

def test_pooled_frozen_shadow_progress_is_not_qualification():
    from app.services import rl_research_service as incumbent
    bars=[]
    for i in range(125):
        p=100+i*.12
        bars.append({"datetime":(date(2026,1,1)+timedelta(days=i)).isoformat(),
                     "open":p,"high":p+1.,"low":p-1.,"close":p})
    context=bars[60:120]
    artifact={"trained_through":bars[119]["datetime"],"context":context,
              "q":np.zeros(g.SHAPE).tolist(),"vis":np.zeros(g.SHAPE,dtype=int).tolist(),
              "incumbent":np.zeros(incumbent.SHAPE).tolist()}
    frozen=bars[119]["datetime"]+"T12:00:00+00:00"
    assert g.forward(artifact,bars,frozen) is None
    assert g.forward(artifact,bars[:121],frozen,2) is None
    snapshot=g.forward(artifact,bars[:123],frozen,2)
    assert snapshot["status"]=="interim_not_qualification"
    assert snapshot["new_bars"]==3 and snapshot["required_bars"]==101
    assert snapshot["automatic_promotion"] is False
    assert snapshot["research_selection"]=="pooled_v2_frozen_shadow_challenger"
    assert np.all(np.asarray(artifact["q"])==0)
    # A later update must not change the already-frozen training weights.
    later=g.forward(artifact,bars[:125],frozen,2)
    assert later["new_bars"]==5 and later["evaluation_hash"]!=snapshot["evaluation_hash"]
    assert later["status"]=="interim_not_qualification"
