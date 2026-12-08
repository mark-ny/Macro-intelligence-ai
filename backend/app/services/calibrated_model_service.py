"""Causal price-only logistic challenger with held-out calibration.
All sample labels start at the next close and mature five sessions later.
Calibration uses a separate chronological segment; final evaluation is
later still. No revised macro releases enter historical features.
"""
from datetime import datetime,timezone
import asyncio
import numpy as np
from app.cache import clear_cache,ttl_cache
from app.database import get_supabase
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.adaptive_model_service import fit,predict
MODEL="calibrated-multiscale-price-v1"
SHADOW_MODEL="calibrated-shrinkage-shadow-v1"
COST=0.10
LOOKBACK=120

def feature(p,i):
    if i<LOOKBACK:return None
    a=np.asarray(p[i-LOOKBACK:i+1],dtype=float)
    if not np.isfinite(a).all() or (a<=0).any():return None
    return np.array([a[-1]/a[-6]-1,a[-1]/a[-21]-1,a[-1]/a[-61]-1,a[-1]/a[0]-1,
                     np.std(np.diff(np.log(a[-21:]))),a[-1]/np.mean(a[-21:])-1,
                     a[-1]/np.mean(a[-61:])-1],dtype=float)

def samples(p):
    rows=[]
    for i in range(LOOKBACK,len(p)-6):
        x=feature(p,i)
        if x is None:continue
        move=(p[i+6]/p[i+1]-1)*100
        if np.isfinite(move):rows.append((i,i+6,x,float(move>0),move))
    return rows

def calibrator(rows,params):
    # Platt scaling with a bounded logistic mapping and modest shrinkage.
    z=np.array([np.log(np.clip(predict(params,r[2]),1e-5,1-1e-5)/(1-np.clip(predict(params,r[2]),1e-5,1-1e-5))) for r in rows])
    y=np.array([r[3] for r in rows])
    w=np.array([0.,1.])
    for _ in range(250):
        out=1/(1+np.exp(-np.clip(w[0]+w[1]*z,-35,35)))
        grad=np.array([np.mean(out-y),np.mean((out-y)*z)])+0.05*(w-np.array([0.,1.]))
        w-=0.08*grad
    return w.tolist()

def calibrated(p,w):
    p=float(np.clip(p,1e-5,1-1e-5))
    return float(1/(1+np.exp(-np.clip(w[0]+w[1]*np.log(p/(1-p)),-35,35))))

def nonoverlap(rows):
    selected=[];end=-1
    for r in rows:
        if r[0]<end:continue
        selected.append(r);end=r[1]
    return selected

def fit_evaluate(prices,shadow=False):
    prices=np.asarray(prices,dtype=float)
    if not np.isfinite(prices).all() or (prices<=0).any():raise ValueError("Invalid close")
    n=len(prices);rows=samples(prices)
    train_end=int(n*.65);cal_end=int(n*.82)
    train=[r for r in rows if r[1]<train_end][-1000:]
    cal=nonoverlap([r for r in rows if r[0]>=train_end and r[1]<cal_end])
    test=nonoverlap([r for r in rows if r[0]>=cal_end])
    if len(train)<180 or len(cal)<25 or len(test)<25:raise ValueError("Insufficient chronological samples")
    params=fit(train);w=calibrator(cal,params)
    # Select shrinkage using calibration labels only; never tune on the test segment.
    prevalence=float(np.mean([r[3] for r in train]))
    alpha=1.
    if shadow:
        cp=np.array([calibrated(predict(params,r[2]),w) for r in cal])
        cy=np.array([r[3] for r in cal])
        alpha=min((0.,.25,.5,.75,1.),key=lambda a:float(np.mean((a*cp+(1-a)*prevalence-cy)**2)))
    raw=np.array([predict(params,r[2]) for r in test])
    probs=np.array([alpha*calibrated(p,w)+(1-alpha)*prevalence for p in raw]);y=np.array([r[3] for r in test])
    prevalence=float(np.mean([r[3] for r in train]))
    brier=float(np.mean((probs-y)**2));raw_brier=float(np.mean((raw-y)**2));base_brier=float(np.mean((prevalence-y)**2))
    buckets=[]
    for low,high in [(0,.2),(.2,.4),(.4,.6),(.6,.8),(.8,1.000001)]:
        mask=(probs>=low)&(probs<high)
        if mask.any():buckets.append({"low":low,"high":min(high,1),"count":int(mask.sum()),"mean_prediction":round(float(probs[mask].mean()),4),"observed_frequency":round(float(y[mask].mean()),4)})
    side=np.where(probs>=.6,1,np.where(probs<=.4,-1,0))
    moves=np.array([r[4] for r in test]);base=np.sign([r[2][1] for r in test])
    net=side*moves-COST*np.abs(side);baseline=base*moves-COST*np.abs(base)
    prob=alpha*calibrated(predict(params,feature(prices,n-1)),w)+(1-alpha)*prevalence
    eligible=brier<base_brier and brier<=raw_brier
    forecast="long" if eligible and prob>=.6 else "short" if eligible and prob<=.4 else "neutral"
    return {"parameters":{"price_model":params,"platt":w,"shrinkage_alpha":alpha,"training_cutoff_index":train_end,"calibration_cutoff_index":cal_end},
            "training_samples":len(train),"validation_samples":len(test),"probability":round(prob,6),"forecast":forecast,
            "metrics":{"calibration_samples":len(cal),"test_samples":len(test),"brier":round(brier,6),"raw_brier":round(raw_brier,6),"base_brier":round(base_brier,6),
                       "calibration_eligible":bool(eligible),"reliability":buckets,"mean_net_return_pct":round(float(net.mean()),6),"baseline_mean_net_return_pct":round(float(baseline.mean()),6),
                       "methodology":"Chronological 65/17/18 split, purged labels, disjoint calibration and test windows. Brier compares base-rate and raw model; calibration is historical, not a guarantee. Test reused across daily rolling fits, not prospective proof."}}

async def refresh_calibrated(shadow=False):
    version=SHADOW_MODEL if shadow else MODEL
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat();written=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            if db.table("adaptive_model_runs").select("id").eq("asset",asset).eq("model_version",version).eq("run_date",today).limit(1).execute().data:continue
            bars=sorted((b for b in await get_stored_bars(asset) if b["datetime"][:10]<today),key=lambda b:b["datetime"])[-2000:]
            if not bars or (now.date()-datetime.fromisoformat(bars[-1]["datetime"][:10]).date()).days>7:raise ValueError("Missing fresh prices")
            r=await asyncio.to_thread(fit_evaluate,[float(b["close"]) for b in bars],shadow)
            result=db.table("adaptive_model_runs").upsert({"asset":asset,"model_version":version,"run_date":today,"observation_date":bars[-1]["datetime"][:10],**r},on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute()
            written+=len(result.data or [])
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"models_written":written,"asset_errors":errors}

@ttl_cache(seconds=300)
async def get_calibrated(asset):
    r=get_supabase().table("adaptive_model_runs").select("asset,model_version,run_date,observation_date,training_samples,validation_samples,forecast,probability,metrics").eq("asset",asset).eq("model_version",MODEL).order("run_date",desc=True).limit(1).execute().data
    return r[0] if r else None
