from datetime import date,timedelta
import numpy as np
from app.services import gold_risk_learning as g
from app.services import rl_research_service as old

def bars(n=700):
    out=[]
    for i in range(n):
        p=1800+i*.5+30*np.sin(i/8)
        out.append({"datetime":(date(2023,1,1)+timedelta(days=i)).isoformat(),"open":p-1,"high":p+4,"low":p-4,"close":p})
    return out

def test_causal_features_and_training():
    data=bars(300);changed=bars(300)
    for b in changed[240:]:
        for k in ("open","high","low","close"):b[k]*=2
    p,s=g.features(data);p2,s2=g.features(changed)
    assert s[:240]==s2[:240]
    a,v=g.fit_one(p,s,240,1701);b,w=g.fit_one(p2,s2,240,1701)
    assert np.array_equal(a,b) and np.array_equal(v,w)
    assert np.isfinite(a).all()

def test_abstention_and_delay():
    q=np.zeros(g.SHAPE);v=np.zeros(g.SHAPE,dtype=int);s=(1,1,2,1,0)
    q[s+(1,2)]=1
    assert g.choose(q,v,s,0)==0
    v[s+(1,2)]=v[s+(1,1)]=12
    assert g.choose(q,v,s,0)==1
    assert abs(g.pnl([100,110],0,0,1)+g.COST)<1e-8

def test_matched_forward_and_stress():
    data=bars(750);p,s=g.features(data);q,v=g.fit_one(p,s,500,1701)
    os=old.observations(p);oq=old.train(p,os,500)
    r=g.compare(p,s,q,v,oq,os,500,650);z=g.compare(p,s,q,v,oq,os,500,650,.1)
    assert r["steps"]==z["steps"]==149
    assert not r["automatic_promotion"]
    assert z["candidate"]["mean_net_pct"]<=r["candidate"]["mean_net_pct"]+1e-6
    artifact={"q":q.tolist(),"vis":v.tolist(),"incumbent":oq.tolist(),"context":data[440:500],"trained_through":data[499]["datetime"]}
    assert g.forward(artifact,data[:580],data[499]["datetime"]) is None
    f=g.forward(artifact,data,data[499]["datetime"])
    assert f["steps"]==100 and f["start"]==data[500]["datetime"]
    assert not f["automatic_promotion"]
