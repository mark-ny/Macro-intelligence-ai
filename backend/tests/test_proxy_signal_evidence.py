from datetime import datetime,timezone,timedelta
import numpy as np
from app.services.proxy_signal_evidence import measure
from app.services.intraday_learning_service import SHAPE

T=datetime(2026,1,5,tzinfo=timezone.utc)
STATE=(2,2,2,0)
RULE={"model":"turtle_soup","entry":"next_open","stop_factor":1.,"target_r":2.}
EVENT={0:[{"model":"turtle_soup","side":1,"entry":100.,"stop":99.,"target":103.}]}
def fixture():
    bars=[{"datetime":(T+i*timedelta(minutes=15)).isoformat(),"open":100.,"high":100.5,"low":99.5,"close":100.} for i in range(14)]
    data=(None,None,[STATE]*14,[1]*14)
    q=np.zeros(SHAPE);q[STATE+(1,2)]=1
    return bars,data,q

def test_target_success_and_no_small_sample_certification():
    bars,data,q=fixture();bars[1]["high"]=102.5
    r=measure(bars,EVENT,RULE,data,q,0,len(bars))
    assert r["attempts"]==1 and r["target_wins"]==1
    assert r["observed_target_rate"]==1 and r["state"]=="collecting_evidence"
    assert r["known_net_sum_pct"]>0 and not r["automatic_promotion"]

def test_ambiguous_stop_first_and_gap_failure():
    bars,data,q=fixture();bars[1].update(low=98.,high=103.)
    r=measure(bars,EVENT,RULE,data,q,0,len(bars))
    assert r["target_wins"]==0 and r["reasons"]["stop_or_ambiguous"]==1
    bars,data,q=fixture();bars[1]["datetime"]=(T+timedelta(hours=1)).isoformat()
    r=measure(bars,EVENT,RULE,data,q,0,len(bars))
    assert r["unknown"]==1 and r["filled_simulations"]==0 and r["target_wins"]==0

def test_no_model_agreement_no_signal_and_unfilled_counts():
    bars,data,q=fixture()
    assert measure(bars,EVENT,RULE,data,np.zeros(SHAPE),0,len(bars))["attempts"]==0
    for x in bars[1:]:x["low"]=99.9
    r=measure(bars,EVENT,{**RULE,"entry":"retrace"},data,q,0,len(bars))
    assert r["attempts"]==1 and r["filled_simulations"]==0 and r["reasons"]["unfilled"]==1
