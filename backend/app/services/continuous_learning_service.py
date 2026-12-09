"""Bounded multi-horizon sequential price-only challenger.

All observations are causal daily prefixes. 5/20/60-session returns are
weekly/monthly/quarterly *horizons*, not synchronized intraday timeframes.
Structure gates both policies; neither can affect production decisions.
Frozen artifacts are evaluated once on strictly later completed bars.
"""
import asyncio
from datetime import datetime,timezone
from hashlib import sha256
import json
from math import sqrt
from statistics import mean,stdev
import numpy as np
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.market_data_service import get_stored_bars
from app.services.ict_workspace_service import clean_bars
from app.services.price_action_service import confirmed_structure

VERSION="multi-horizon-structure-q-v1"
WARMUP=180
MIN_BARS=650
MAX_BARS=1000
FORWARD_BARS=31
RETRAIN_BARS=60
COST=.05
SHAPE=(3,3,3,2,2,3,3)

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def features(bars):
    prices=np.asarray([b["close"] for b in bars],dtype=float)
    states=[None]*len(bars);gates=[0]*len(bars)
    for i in range(WARMUP-1,len(bars)):
        horizons=[float(prices[i]/prices[i-n]-1) for n in (5,20,60)]
        buckets=tuple(int(np.digitize(r,t)) for r,t in zip(horizons,((-.005,.005),(-.015,.015),(-.04,.04))))
        changes=np.diff(np.log(prices[i-20:i+1]))
        vol=int(np.std(changes)>=.012)
        efficiency=abs(float(changes.sum()))/max(float(np.abs(changes).sum()),1e-12)
        states[i]=buckets+(vol,int(efficiency>=.35))
        event=confirmed_structure(bars[i-WARMUP+1:i+1])
        gates[i]=int(event["side"]) if event else 0
    return prices,states,gates

def allowed(gate):
    return (0,gate) if gate else (0,)

def choose(q,state,position,gate):
    row=q[state+(position+1,)]
    # Flat wins ties; an independent model may abstain, never reverse structure.
    return max(allowed(gate),key=lambda a:(float(row[a+1]),a==0))

def train(prices,states,gates,stop,epochs=8):
    q=np.zeros(SHAPE,dtype=float);rng=np.random.default_rng(2602)
    for epoch in range(epochs):
        pos=0
        for i in range(WARMUP-1,stop-1):
            last=i==stop-2
            permitted=allowed(gates[i])
            target=0 if last else int(rng.choice(permitted)) if rng.random()<.25 else choose(q,states[i],pos,gates[i])
            reward=float(pos*(prices[i+1]/prices[i]-1)*100-COST*abs(target-pos))
            index=states[i]+(pos+1,target+1)
            future=0. if last else max(float(q[states[i+1]+(target+1,a+1)]) for a in allowed(gates[i+1]))
            q[index]+=.08*(reward+.95*future-q[index])
            pos=target
    return q

def evaluate(prices,states,gates,q,start,stop):
    pos=baseline_pos=0;net=[];base=[];turnover=0;losses={};actions={"long":0,"short":0,"neutral":0}
    for i in range(start,stop-1):
        final=i==stop-2
        target=0 if final else choose(q,states[i],pos,gates[i])
        trend=states[i][1]-1
        baseline=0 if final or trend!=gates[i] else trend
        change=float((prices[i+1]/prices[i]-1)*100)
        a=pos*change-COST*abs(target-pos);b=baseline_pos*change-COST*abs(baseline-baseline_pos)
        net.append(float(a));base.append(float(b));turnover+=abs(target-pos)
        if a<0:
            reason="turnover_cost" if pos*change>=0 else "adverse_high_volatility" if states[i][3] else "adverse_trending" if states[i][4] else "adverse_ranging"
            losses[reason]=losses.get(reason,0)+1
        actions[{-1:"short",0:"neutral",1:"long"}[target]]+=1
        pos,baseline_pos=target,baseline
    n=len(net);delta=[a-b for a,b in zip(net,base)]
    def dd(v):
        curve=np.r_[0,np.cumsum(v)]
        return round(float(np.max(np.maximum.accumulate(curve)-curve)),4)
    return {"steps":n,"candidate_mean_pct":round(mean(net),6) if n else None,"baseline_mean_pct":round(mean(base),6) if n else None,
            "paired_difference_pct":round(mean(delta),6) if n else None,
            "descriptive_lower_pct":round(mean(delta)-2*stdev(delta)/sqrt(n),6) if n>1 else None,
            "candidate_drawdown_pct":dd(net),"baseline_drawdown_pct":dd(base),"turnover":turnover,"actions":actions,"loss_reasons":losses,
            "cost_per_turnover_pct":COST,"methodology":"Delayed close fill, prior exposure earns the next return, explicit turnover cost, flat at boundaries. Additive percentage drawdown, not equity drawdown."}

def train_cohort(bars):
    if len(bars)<MIN_BARS:raise ValueError("Insufficient history")
    prices,states,gates=features(bars)
    split=int(len(bars)*.7)
    q=train(prices,states,gates,split)
    historical=evaluate(prices,states,gates,q,split,len(bars))
    historical.update({"training_bars":split,"validation_bars":len(bars)-split,"train_end":bars[split-1]["datetime"],"validation_start":bars[split]["datetime"],"validation_end":bars[-1]["datetime"],
        "status":"historical_method_diagnostic","note":"Historical data may have been used by earlier experiments. This is not independent prospective evidence."})
    # Fixed hyperparameters, refit on the full known prefix. The historical
    # diagnostic is explicitly not the result of this final frozen artifact.
    q=train(prices,states,gates,len(bars))
    artifact={"q":q.tolist(),"shape":list(SHAPE),"context":bars[-WARMUP:],"training_hash":digest(bars),
              "training_bars":len(bars),"trained_through":bars[-1]["datetime"],"version":VERSION}
    return artifact,historical

def forward_sample(artifact,bars,frozen_at):
    cutoff=frozen_at[:10];after=[b for b in bars if b["datetime"]>artifact["trained_through"]]
    future=[b for b in after if b["datetime"]>cutoff]
    if len(future)<FORWARD_BARS:return None
    future=future[:FORWARD_BARS]
    # Include observed context after training and before first prospective
    # decision. Frozen historical prefix prevents vendor revisions changing it.
    bridge=[b for b in after if b["datetime"]<=cutoff]
    data=artifact["context"]+bridge+future
    for a,b in zip(data,data[1:]):
        if not 0<(datetime.fromisoformat(b["datetime"])-datetime.fromisoformat(a["datetime"])).days<=7:
            return {"status":"coverage_unknown","steps":0,"start":future[0]["datetime"],"end":future[-1]["datetime"]}
    q=np.asarray(artifact["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid frozen artifact")
    prices,states,gates=features(data)
    start=len(data)-len(future)
    result=evaluate(prices,states,gates,q,start,len(data))
    result.update({"status":"review_required" if result["candidate_mean_pct"]>0 and (result["descriptive_lower_pct"] or 0)>0 and result["candidate_drawdown_pct"]<=result["baseline_drawdown_pct"] else "no_demonstrated_edge",
                   "start":future[0]["datetime"],"end":future[-1]["datetime"],"evaluation_hash":digest(future)})
    return result

async def _refresh_learning(asset):
    db=get_supabase();now=datetime.now(timezone.utc)
    try:
        bars=clean_bars(await get_stored_bars(asset),now)[-MAX_BARS:]
        if len(bars)<MIN_BARS:return {"state":"insufficient_history","asset":asset,"asset_errors":{}}
        if (now.date()-datetime.fromisoformat(bars[-1]["datetime"]).date()).days>7:raise ValueError("Stale prices")
        rows=db.table("price_learning_cohorts").select("*").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(1).execute().data
        latest=rows[0] if rows else None
        evaluated=0
        if latest and latest["forward"] is None:
            result=await asyncio.to_thread(forward_sample,latest["artifact"],bars,latest["frozen_at"])
            if result is None:return {"state":"collecting_forward","asset":asset,"asset_errors":{}}
            saved=db.table("price_learning_cohorts").update({"forward":result,"evaluated_at":now.isoformat()}).eq("id",latest["id"]).is_("evaluated_at","null").execute()
            if not saved.data:return {"state":"concurrent_evaluation","asset":asset,"asset_errors":{}}
            evaluated=1
        if latest and sum(b["datetime"]>latest["observation_date"] for b in bars)<RETRAIN_BARS:
            clear_cache();return {"state":"awaiting_new_observations","asset":asset,"evaluated":evaluated,"asset_errors":{}}
        artifact,historical=await asyncio.to_thread(train_cohort,bars)
        frozen=datetime.now(timezone.utc)
        row={"asset":asset,"version":VERSION,"observation_date":bars[-1]["datetime"],"frozen_at":frozen.isoformat(),"artifact":artifact,"historical":historical}
        saved=db.table("price_learning_cohorts").upsert(row,on_conflict="asset,version,observation_date",ignore_duplicates=True).execute()
        clear_cache();return {"state":"frozen","asset":asset,"written":len(saved.data or []),"evaluated":evaluated,"asset_errors":{}}
    except Exception as exc:return {"state":"failed","asset_errors":{asset:type(exc).__name__}}

@ttl_cache(seconds=120)
async def get_learning(asset):
    db=get_supabase()
    rows=db.table("price_learning_cohorts").select("id,asset,version,observation_date,frozen_at,historical,forward,evaluated_at").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(12).execute().data
    completed=[r for r in rows if r["forward"] and r["forward"].get("steps",0)>0]
    return {"asset":asset,"version":VERSION,"latest":rows[0] if rows else None,"history":rows,
            "forward_cohorts":len(completed),"forward_steps":sum(r["forward"]["steps"] for r in completed),
            "automatic_promotion":False,"retrain_new_bars":RETRAIN_BARS,"prospective_bars_required":FORWARD_BARS,
            "methodology":"Frozen multi-horizon Q-learning with 5/20/60-session price returns, volatility and trend-efficiency regimes, confirmed-structure action mask and position state. Evaluates frozen weights on 31 strictly post-freeze completed bars, then retrains only after 60 new bars. All artifacts preserved; no production weights changed. Provider history may be revised; diagnostic returns are not live executions."}

async def refresh_learning(asset):
    result=await _refresh_learning(asset)
    if asset=="XAUUSD":
        from app.services.gold_risk_learning import refresh
        challenger=await refresh()
        result["risk_challenger"]=challenger
        from app.services.gold_pooled_learning import refresh as refresh_pooled
        pooled=await refresh_pooled()
        result["pooled_challenger"]=pooled
        result["asset_errors"]={**result.get("asset_errors",{}),**challenger.get("asset_errors",{}),**pooled.get("asset_errors",{})}
    return result
