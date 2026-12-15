"""Bounded warm-start Q challenger. Preserve frozen incumbent and test later."""
from datetime import timedelta
import numpy as np
from app.services import gold_broker_learning as engine
from app.services.intraday_learning_service import SHAPE,allowed,action
from app.services.continuous_learning_service import digest
from app.services.tickerall_service import parse

VERSION="native-retention-challenger-v1"
MIN_NEW=100
def fit(frames,feature_fn,previous,min_new=MIN_NEW):
    if not previous:return None
    prior=previous["artifact"];cutoff=parse(prior["trained_through"])
    old=np.asarray(prior["q"],dtype=float)
    if old.shape!=SHAPE or not np.isfinite(old).all():raise ValueError("Invalid prior policy")
    prices,stamps,states,gates=feature_fn(frames);bars=frames["M15"]
    # A transition belongs to new data only if both observations follow cutoff.
    # It must be contiguous and have a valid causal feature state.
    eligible=[i for i in range(len(bars)-1) if stamps[i]>cutoff and states[i] is not None and stamps[i+1]-stamps[i]==timedelta(minutes=15)]
    if len(eligible)<min_new:return None
    eligible_set=set(eligible)
    q=old.copy();rng=np.random.default_rng(2206);seen=set();failures={};updates=0
    # Reset exposure at discontinuities. Rehearse adverse observed transitions
    # in a fixed bounded buffer, rather than inventing counterfactual outcomes.
    adverse=[]
    def learn(item):
        nonlocal updates
        idx,reward,nxt,p,g=item
        future=0 if nxt is None else max(float(q[nxt+(p+1,j+1)]) for j in allowed(g))
        q[idx]+=.06*(reward+.95*future-q[idx])
        # Fixed proximal anchor limits drift on previously learned cells.
        q[idx]=.98*q[idx]+.02*old[idx]
        seen.add(idx);updates+=1
    for epoch in range(4):
        pos=0;last=-2
        for i in eligible:
            if i!=last+1:pos=0
            terminal=i==eligible[-1] or states[i+1] is None or i+1 not in eligible_set
            a=0 if terminal else int(rng.choice(allowed(gates[i]))) if rng.random()<.15 else action(q,states[i],pos,gates[i])
            move=float(pos*(prices[i+1]/prices[i]-1)*100);reward=move-engine.cost(bars[i+1])*abs(a-pos)
            item=(states[i]+(pos+1,a+1),reward,None if terminal else states[i+1],a,gates[i+1])
            learn(item)
            if reward<0:
                why="cost_drag" if move>=0 else "adverse_high_volatility" if states[i][-1] else "adverse_move"
                if epoch==0:failures[why]=failures.get(why,0)+1
                adverse.append(item)
                if len(adverse)>128:adverse.pop(0)
            if i%16==0 and adverse:learn(adverse[int(rng.integers(len(adverse)))])
            pos=a;last=i
    learned=old!=0
    untouched=np.ones(SHAPE,dtype=bool)
    for idx in seen:untouched[idx]=False
    if not np.array_equal(q[untouched],old[untouched]):raise RuntimeError("UnvisitedWeightChanged")
    regime_audit={}
    for i,name in enumerate(("normal_volatility","high_volatility")):
        mask=(slice(None),slice(None),slice(None),i)
        old_group=old[mask];new_group=q[mask];untouched_group=untouched[mask]
        regime_audit[name]={"new_transitions":sum(states[j][-1]==i for j in eligible),"prior_nonzero":int((old_group!=0).sum()),"preserved_unvisited":int(((old_group!=0)&untouched_group).sum()),"changed_prior":int(((old_group!=0)&(old_group!=new_group)).sum()),"unvisited_exact":bool(np.array_equal(old_group[untouched_group],new_group[untouched_group]))}
    return {"version":VERSION,"q":q.tolist(),"prior_id":previous["id"],"prior_hash":digest(prior["q"]),"weight_hash":digest(q.tolist()),"trained_through":bars[-1]["datetime"],"training":{"new_transitions":len(eligible),"regime_audit":regime_audit,"updates":updates,"rehearsal_buffer":len(adverse),"prior_nonzero_cells":int(learned.sum()),"unvisited_prior_cells_preserved":int((learned&untouched).sum()),"changed_prior_cells":int((learned&(q!=old)).sum()),"mean_abs_weight_change":float(np.abs(q-old).mean()),"observed_failure_reasons":failures,"automatic_promotion":False}}

def compare(data,bars,challenger,incumbent,start,end):
    q=np.asarray(challenger["q"],dtype=float)
    if challenger["version"]!=VERSION or q.shape!=SHAPE or not np.isfinite(q).all() or digest(challenger["q"])!=challenger["weight_hash"]:raise ValueError("Invalid retention challenger")
    result=engine.challenger_comparison(data,bars,q,incumbent,start,end,challenger["training"])
    return {**result,"prior_id":challenger["prior_id"],"weight_hash":challenger["weight_hash"],"selection":"independent_review_only","automatic_promotion":False}
