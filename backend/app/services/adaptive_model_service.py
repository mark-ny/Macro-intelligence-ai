"""Lightweight supervised research model; price-only, never automatic execution.

Each label is the direction from next-session close to five sessions later.
Walk-forward training includes only labels realized by each prediction date.
Returns use non-overlapping positions, 10 bps total simulated cost. No
macro vintage data, no live profitability claim, no RL promotion.
"""
from datetime import datetime,timezone
from math import isfinite
import numpy as np
from app.database import get_supabase
from app.cache import clear_cache,ttl_cache
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars

MODEL="price-logistic-walkforward-v1"
HORIZON=5
FEE_PCT=0.10
LOOKBACK=60
MIN_TRAIN=120

def features(prices,i):
    if i<LOOKBACK: return None
    p=np.asarray(prices[i-LOOKBACK:i+1],dtype=float)
    if not np.isfinite(p).all() or (p<=0).any(): return None
    return np.array([p[-1]/p[-6]-1,p[-1]/p[-21]-1,p[-1]/p[0]-1,np.std(np.diff(np.log(p[-21:])))],dtype=float)

def samples(prices):
    rows=[]
    for i in range(LOOKBACK,len(prices)-HORIZON-1):
        x=features(prices,i)
        if x is None: continue
        entry,exit=prices[i+1],prices[i+1+HORIZON]
        if min(entry,exit)<=0 or not all(isfinite(p) for p in (entry,exit)):continue
        move=(exit/entry-1)*100
        rows.append((i,i+HORIZON+1,x,float(move>0),move))
    return rows

def fit(rows):
    x=np.stack([r[2] for r in rows]); y=np.array([r[3] for r in rows])
    mean=x.mean(axis=0); scale=np.maximum(x.std(axis=0),1e-8)
    z=np.column_stack([np.ones(len(x)),(x-mean)/scale])
    w=np.zeros(z.shape[1])
    for _ in range(200):
        p=1/(1+np.exp(-np.clip(z@w,-35,35)))
        gradient=z.T@(p-y)/len(y)+0.05*np.r_[0,w[1:]]
        w-=0.15*gradient
    return {"mean":mean.tolist(),"scale":scale.tolist(),"weights":w.tolist()}

def predict(params,x):
    z=np.r_[1,(x-np.array(params["mean"]))/np.array(params["scale"])]
    return float(1/(1+np.exp(-np.clip(z@np.array(params["weights"]),-35,35))))

def direction(prob):
    return 1 if prob>=0.58 else -1 if prob<=0.42 else 0

def walk_forward(prices):
    rows=samples(prices)
    returns=[]; baseline=[]; correct=[]; last_exit=-1; params=None; fit_at=-10000
    for row in rows:
        i,end,x,label,move=row
        train=[r for r in rows if r[1]<=i]
        if len(train)<MIN_TRAIN: continue
        if params is None or i-fit_at>=60:
            params=fit(train[-1000:]);fit_at=i
        if i<last_exit:continue
        prob=predict(params,x);side=direction(prob)
        base=1 if x[1]>0 else -1 if x[1]<0 else 0
        returns.append(side*move-FEE_PCT*abs(side))
        baseline.append(base*move-FEE_PCT*abs(base))
        if side:correct.append(int(side*move>0))
        last_exit=end
    n=len(returns)
    return {"evaluated":n,"directional_trades":len(correct),"directional_accuracy":round(sum(correct)/len(correct),4) if correct else None,
            "mean_net_return_pct":round(float(np.mean(returns)),4) if n else None,
            "baseline_mean_net_return_pct":round(float(np.mean(baseline)),4) if n else None,"cost_pct":FEE_PCT,
            "methodology":"Price-only, chronological refits every 60 sessions, realized-label cutoff, non-overlapping 5-session windows, next-close entry. No macro vintage backtest."}

async def refresh_models():
    db=get_supabase(); now=datetime.now(timezone.utc); today=now.date().isoformat()
    written=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            exists=db.table("adaptive_model_runs").select("id").eq("asset",asset).eq("model_version",MODEL).eq("run_date",today).limit(1).execute().data
            if exists:continue
            bars=[b for b in await get_stored_bars(asset) if b["datetime"][:10]<today][-2000:]
            if not bars or (now.date()-datetime.fromisoformat(bars[-1]["datetime"][:10]).date()).days>7:
                raise ValueError("No fresh completed daily observations")
            prices=[float(b["close"]) for b in bars]
            rows=samples(prices)
            if len(rows)<MIN_TRAIN:raise ValueError("Insufficient matured labels")
            metrics=walk_forward(prices)
            params=fit(rows[-1000:]);prob=predict(params,features(prices,len(prices)-1))
            side=direction(prob)
            db.table("adaptive_model_runs").upsert({"asset":asset,"model_version":MODEL,"run_date":today,"observation_date":bars[-1]["datetime"][:10],
                "training_samples":min(1000,len(rows)),"validation_samples":metrics["evaluated"],"parameters":params,"metrics":metrics,
                "forecast":{1:"long",-1:"short",0:"neutral"}[side],"probability":round(prob,6)},on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute()
            written+=1
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"models_written":written,"asset_errors":errors}

@ttl_cache(seconds=300)
async def get_model(asset):
    rows=get_supabase().table("adaptive_model_runs").select("asset,model_version,run_date,observation_date,training_samples,validation_samples,metrics,forecast,probability").eq("asset",asset).eq("model_version",MODEL).order("run_date",desc=True).limit(1).execute().data
    return rows[0] if rows else None
