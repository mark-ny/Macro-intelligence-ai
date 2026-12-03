"""Read-only synchronized returns comparison. No substitution or basis claims."""
import asyncio
from datetime import timedelta
from math import isfinite
import numpy as np
from app.database import get_supabase
from app.services import marginpad_service as mp,gold_broker_learning as gold,tickerall_service as feed

def paired_returns(left,right):
    a={feed.parse(b["datetime"]):float(b["close"]) for b in left}
    b={feed.parse(x["datetime"]):float(x["close"]) for x in right}
    times=sorted(a.keys()&b.keys());pairs=[]
    for start,end in zip(times,times[1:]):
        if end-start!=timedelta(minutes=15):continue
        x,y=a[end]/a[start]-1,b[end]/b[start]-1
        if isfinite(x) and isfinite(y):pairs.append((x,y))
    if len(pairs)<20:return {"samples":len(pairs),"correlation":None,"state":"insufficient_overlap"}
    x,y=np.asarray(pairs).T
    corr=float(np.corrcoef(x,y)[0,1]) if np.std(x)>0 and np.std(y)>0 else None
    return {"samples":len(pairs),"correlation":corr if corr is not None and isfinite(corr) else None,"state":"observed","as_of":times[-1].isoformat()}

def compare():
    if not mp.enabled():return {"state":"disabled","comparisons":{}}
    bars=mp.rows("M15",600)
    comparisons={};errors={}
    try:comparisons["tickerall_gold"]=paired_returns(bars,gold.read("M15",600))
    except Exception as exc:errors["tickerall_gold"]=type(exc).__name__
    try:
        q=get_supabase().table("intraday_prices").select("bar_start,close").eq("asset","NQ").order("bar_start",desc=True).limit(600).execute().data
        comparisons["qqq_reference"]=paired_returns(bars,[{"datetime":x["bar_start"],"close":x["close"]} for x in q if feed.parse(x["bar_start"])+timedelta(minutes=15)<=mp.now()])
    except Exception as exc:errors["qqq_reference"]=type(exc).__name__
    return {"state":"partial" if errors else "observed","comparisons":comparisons,"errors":errors,"methodology":"Exact aligned completed 15-minute returns only; QQQ and Gold are separate instruments, never used as substitute NAS100 candles."}
