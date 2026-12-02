import numpy as np
from app.services.rl_research_service import observations,train,evaluate,reward,greedy,SHAPE,LOOKBACK,evaluate_segment

def prices():
    x=np.arange(450)
    return 100+x*.03+np.sin(x/11)*3

def test_causal_states_and_training_cutoff():
    p=prices();changed=p.copy();changed[300:]*=2
    s=observations(p);t=observations(changed)
    assert s[:300]==t[:300]
    assert np.array_equal(train(p,s,300),train(changed,t,300))

def test_reward_delays_new_exposure_and_charges_turnover():
    p=[100,110]
    assert abs(reward(p,0,0,1)+0.05)<1e-9
    assert abs(reward(p,0,1,-1)-9.9)<1e-9
    assert greedy(np.zeros(SHAPE),(0,0,0),0)==0

def test_episodes_and_walk_forward():
    p=prices();s=observations(p);q=train(p,s,260)
    assert q.shape==SHAPE and np.isfinite(q).all() and np.any(q!=0)
    r,b,t=evaluate_segment(p,s,q,260,320)
    assert len(r)==len(b)==59 and t>=0
    result=evaluate(p,s)
    assert result["folds"]>=1 and result["evaluated"]>0 and result["status"]=="experimental"
