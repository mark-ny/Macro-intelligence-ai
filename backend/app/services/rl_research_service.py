"""Bounded offline Q-learning research, not an execution system.

At close t, observe causal price features and current exposure. The chosen
target exposure is filled at close t+1. Reward includes the old exposure's
t->t+1 return and the turnover cost of the new target. This is a sequential
MDP with exposure in state, delayed execution and discounted future reward.
Episodes liquidate at their final close. No market impact or broker fills
are modeled. Validation segments are strictly later than training prefixes.
"""
import asyncio
from datetime import datetime, timezone
import numpy as np
from app.cache import clear_cache, ttl_cache
from app.database import get_supabase
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars

MODEL="offline-q-learning-v1"
LOOKBACK=20
MIN_TRAIN=260
BLOCK=120
COST=0.05 # percent of notional per unit of exposure turnover
GAMMA=0.95
ALPHA=0.08
ACTIONS=(-1,0,1)
SHAPE=(3,3,2,3,3)

def observations(prices):
    p=np.asarray(prices,dtype=float)
    if not np.isfinite(p).all() or (p<=0).any():
        raise ValueError("Invalid completed prices")
    states=[]
    for i in range(len(p)):
        if i<LOOKBACK:
            states.append(None)
            continue
        r5=p[i]/p[i-5]-1
        r20=p[i]/p[i-20]-1
        vol=float(np.std(np.diff(np.log(p[i-20:i+1]))))
        states.append((int(np.digitize(r5,[-0.005,0.005])),int(np.digitize(r20,[-0.015,0.015])),int(vol>=0.012)))
    return states

def reward(prices,i,position,target):
    return float(position*(prices[i+1]/prices[i]-1)*100-COST*abs(target-position))

def greedy(q,state,position):
    row=q[state+(position+1,)]
    # Equal Q-values favor flat exposure instead of an arbitrary short.
    best=max(float(row[0]),float(row[1]),float(row[2]))
    for action in (0,-1,1):
        if best-float(row[action+1])<=1e-10:
            return action
    return 0

def train(prices,states,stop,epochs=12):
    """stop is exclusive; no update accesses prices[stop] or later."""
    q=np.zeros(SHAPE,dtype=float)
    rng=np.random.default_rng(1701)
    for epoch in range(epochs):
        position=0
        epsilon=max(0.05,0.35*(1-epoch/max(1,epochs)))
        for i in range(LOOKBACK,stop-1):
            s=states[i]+(position+1,)
            final=i==stop-2
            target=0 if final else int(rng.choice(ACTIONS)) if rng.random()<epsilon else greedy(q,states[i],position)
            r=reward(prices,i,position,target)
            next_value=0.0 if final else float(np.max(q[states[i+1]+(target+1,)]))
            q[s+(target+1,)]+=ALPHA*(r+GAMMA*next_value-q[s+(target+1,)])
            position=target
    return q

def evaluate_segment(prices,states,q,start,stop):
    position=baseline_position=0
    returns=[];baseline=[];turnover=0
    for i in range(start,stop-1):
        final=i==stop-2
        target=0 if final else greedy(q,states[i],position)
        base=0 if final else 1 if states[i][1]==2 else -1 if states[i][1]==0 else 0
        returns.append(reward(prices,i,position,target))
        baseline.append(reward(prices,i,baseline_position,base))
        turnover+=abs(target-position)
        position,baseline_position=target,base
    return returns,baseline,turnover

def evaluate(prices,states):
    net=[];baseline=[];turnover=0;folds=0
    # The training prefix ends at start. Each validation segment begins
    # flat and liquidates, so no P&L crosses evaluation boundaries.
    for start in range(MIN_TRAIN,len(prices)-1,BLOCK):
        stop=min(start+BLOCK,len(prices))
        if stop-start<30:break
        q=train(prices,states,start)
        r,b,t=evaluate_segment(prices,states,q,start,stop)
        net.extend(r);baseline.extend(b);turnover+=t;folds+=1
    def drawdown(values):
        curve=np.r_[0,np.cumsum(values)]
        return round(float(np.max(np.maximum.accumulate(curve)-curve)),4)
    n=len(net)
    return {"evaluated":n,"folds":folds,"turnover_units":turnover,"mean_net_return_pct":round(float(np.mean(net)),6) if n else None,
            "baseline_mean_net_return_pct":round(float(np.mean(baseline)),6) if n else None,
            "additive_drawdown_pct":drawdown(net) if n else None,"baseline_additive_drawdown_pct":drawdown(baseline) if n else None,
            "cost_per_turnover_pct":COST,"status":"experimental",
            "methodology":"Chronological expanding-prefix Q-learning, delayed close execution, position-state transitions, explicit turnover costs, non-overlapping validation folds. Additive drawdown is not portfolio equity drawdown."}

def train_and_evaluate(prices,states):
    return evaluate(prices,states),train(prices,states,len(prices))

async def refresh_rl():
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat()
    written=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            existing=db.table("adaptive_model_runs").select("id").eq("asset",asset).eq("model_version",MODEL).eq("run_date",today).limit(1).execute().data
            if existing:continue
            bars=sorted((b for b in await get_stored_bars(asset) if b["datetime"][:10]<today),key=lambda b:b["datetime"])[-1600:]
            if len(bars)<MIN_TRAIN+30 or (now.date()-datetime.fromisoformat(bars[-1]["datetime"][:10]).date()).days>7:
                raise ValueError("Insufficient recent completed observations")
            prices=np.asarray([float(b["close"]) for b in bars])
            states=observations(prices)
            metrics,q=await asyncio.to_thread(train_and_evaluate,prices,states)
            action=greedy(q,states[-1],0)
            result=db.table("adaptive_model_runs").upsert({
                "asset":asset,"model_version":MODEL,"run_date":today,"observation_date":bars[-1]["datetime"][:10],
                "training_samples":len(prices)-LOOKBACK-1,"validation_samples":metrics["evaluated"],
                "parameters":{"q_values":q.tolist(),"shape":list(SHAPE),"gamma":GAMMA,"alpha":ALPHA,"cost_pct":COST,
                              "state_definition":"5-day trend, 20-day trend, 20-day volatility, current exposure"},
                "metrics":metrics,"forecast":{-1:"short",0:"neutral",1:"long"}[action],"probability":None},
                on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute()
            written+=len(result.data or [])
        except Exception as exc:
            errors[asset]=type(exc).__name__
    clear_cache()
    return {"models_written":written,"asset_errors":errors}

@ttl_cache(seconds=300)
async def get_model(asset):
    rows=get_supabase().table("adaptive_model_runs").select("asset,model_version,run_date,observation_date,training_samples,validation_samples,metrics,forecast").eq("asset",asset).eq("model_version",MODEL).order("run_date",desc=True).limit(1).execute().data
    return rows[0] if rows else None
