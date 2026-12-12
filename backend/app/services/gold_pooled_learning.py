"""Pooled-state daily Gold Double Q challenger. Research only.
Fixed lower-dimensional state reduces sparsity. Repeated training visits are
not independent observations; evaluation and qualification remain unchanged.
Completed spot-price OHLC; never merge with native broker candles.
All features use the observed prefix. Fill at next close, not signal close.
Historical comparison uses fixed disjoint later windows; frozen forward
policy is never refitted on its evaluation observations.
"""
import asyncio
from collections import Counter
from datetime import datetime, timezone
import numpy as np
from app.cache import clear_cache
from app.database import get_supabase
from app.services import rl_research_service as incumbent
from app.services.continuous_learning_service import digest
from app.services.ict_workspace_service import clean_bars
from app.services.market_data_service import get_stored_bars

VERSION="gold-risk-double-q-pooled-v2"
# Separate research-only daily evidence for the frozen challenger. This
# intentionally does not affect shadow_model_reviews or production signals.
PROGRESS_VERSION="gold-risk-double-q-pooled-v2-progress"
WARM=60
MIN=650
MAX=1600
FORWARD=101
RETRAIN=120
COST=.05
SEEDS=(1701,2602,1906)
SHAPE=(3,3,2,3,3)
NAMES={-1:"short",0:"neutral",1:"long"}

def features(bars):
    p=np.array([float(b["close"]) for b in bars])
    h=np.array([float(b["high"]) for b in bars])
    l=np.array([float(b["low"]) for b in bars])
    o=np.array([float(b["open"]) for b in bars])
    if not np.isfinite([p,h,l,o]).all() or min(p.min(),h.min(),l.min(),o.min())<=0 or np.any(l>np.minimum(o,p)) or np.any(h<np.maximum(o,p)):
        raise ValueError("Invalid OHLC")
    states=[None]*len(p)
    for i in range(WARM,len(p)):
        # Fixed pooled 5/60-session trend and 20-session volatility states.
        vol=float(np.std(np.diff(np.log(p[i-20:i+1]))))
        scale=max(vol,.003)
        fast=int(np.digitize(p[i]/p[i-5]-1,[-scale,scale]))
        slow=int(np.digitize(p[i]/p[i-60]-1,[-4*scale,4*scale]))
        states[i]=(fast,slow,int(vol>=.012))
    return p,states

def allowed(s):
    # Coarse trend state; research-only policy with flat always available.
    return (0,-1,1)

def choose(q,vis,s,pos):
    idx=s+(pos+1,)
    row=q[idx]
    best=max(allowed(s),key=lambda a:(float(row[a+1]),a==0))
    # Sparse state/action evidence and small edge both mean abstention.
    if best and (vis[idx+(best+1,)]<8 or vis[idx+(1,)]<8 or row[best+1]-row[1]<.01):
        return 0
    return best

def choose_pair(a,b,vis,s,pos):
    idx=s+(pos+1,)
    row=(a[idx]+b[idx])*.5
    best=max(allowed(s),key=lambda action:(float(row[action+1]),action==0))
    if best and (vis[idx+(best+1,)]<8 or vis[idx+(1,)]<8 or row[best+1]-row[1]<.01):
        return 0
    return best

def pnl(p,i,pos,target,cost=COST):
    return float(pos*(p[i+1]/p[i]-1)*100-cost*abs(target-pos))

def fit_one(p,states,stop,seed):
    a=np.zeros(SHAPE);b=np.zeros(SHAPE);vis=np.zeros(SHAPE,dtype=int)
    rng=np.random.default_rng(seed)
    for epoch in range(12):
        pos=0
        for i in range(WARM,stop-1):
            s=states[i];idx=s+(pos+1,);last=i==stop-2
            opts=allowed(s)
            target=0 if last else int(rng.choice(opts)) if rng.random()<max(.15,.6*(1-epoch/12)) else choose_pair(a,b,vis,s,pos)
            # Penalize excess turnover and high-volatility exposure in the
            # training objective only; reported returns use real cost model.
            reward=pnl(p,i,pos,target)-.01*abs(target-pos)-.01*abs(target)*s[-1]
            q,other=(a,b) if rng.random()<.5 else (b,a)
            future=0.
            if not last:
                ns=states[i+1];nidx=ns+(target+1,)
                best=max(allowed(ns),key=lambda x:(float(q[nidx+(x+1,)]),x==0))
                future=float(other[nidx+(best+1,)])
            key=idx+(target+1,)
            q[key]+=.05*(reward+.95*future-q[key]);vis[key]+=1
            pos=target
    return (a+b)*.5,vis

def fit(p,states,stop):
    # Average predeclared seeds, no selection on held-out performance.
    results=[fit_one(p,states,stop,s) for s in SEEDS]
    return np.mean([x[0] for x in results],axis=0),np.min([x[1] for x in results],axis=0)

def stats(values):
    x=np.array(values,dtype=float)
    # Unlevered equity proxy; not a broker account or margin simulation.
    equity=np.r_[1.,np.cumprod(np.maximum(0,1+x/100))]
    peak=np.maximum.accumulate(equity)
    dd=100*np.max(1-equity/peak)
    gains=float(x[x>0].sum());losses=float(-x[x<0].sum())
    return {"mean_net_pct":round(float(x.mean()),6),"equity_drawdown_pct":round(float(dd),4),
            "profit_factor":round(gains/losses,4) if losses else None,
            "net_compounded_pct":round(float((equity[-1]-1)*100),4)}

def compare(p,states,q,vis,old,old_states,start,stop,cost=COST):
    pos=base=0;net=[];ref=[];losses=Counter();regimes={};turnover=base_turnover=exposed=0
    for i in range(start,stop-1):
        last=i==stop-2;s=states[i]
        target=0 if last else choose(q,vis,s,pos)
        benchmark=0 if last else incumbent.greedy(old,old_states[i],base)
        r=pnl(p,i,pos,target,cost);z=pnl(p,i,base,benchmark,cost)
        net.append(r);ref.append(z)
        turnover+=abs(target-pos);base_turnover+=abs(benchmark-base);exposed+=int(pos!=0)
        regime=("high_vol" if s[-1] else "normal_vol")+"_"+("up" if s[1]==2 else "down" if s[1]==0 else "range")
        bucket=regimes.setdefault(regime,{"steps":0,"net_pct":0.,"incumbent_net_pct":0.})
        bucket["steps"]+=1;bucket["net_pct"]+=r;bucket["incumbent_net_pct"]+=z
        if r<0:losses["turnover_drag" if pos*(p[i+1]/p[i]-1)>=0 else "adverse_"+regime]+=1
        pos,base=target,benchmark
    return {"steps":len(net),"exposed_steps":exposed,"turnover":turnover,"incumbent_turnover":base_turnover,
            "candidate":stats(net),"incumbent":stats(ref),"loss_reasons":dict(losses),"regimes":regimes,
            "cost_pct":cost,"automatic_promotion":False}

def qualifies(r,stress):
    c=r["candidate"];b=r["incumbent"]
    return (r["steps"]>=100 and r["exposed_steps"]>=30 and c["mean_net_pct"]>max(0,b["mean_net_pct"])
            and c["equity_drawdown_pct"]<=min(10,b["equity_drawdown_pct"])
            and (c["profit_factor"] or 0)>1.5 and stress["candidate"]["mean_net_pct"]>0)

def cohort(bars):
    if len(bars)<MIN:raise ValueError("Insufficient history")
    p,s=features(bars);old_s=incumbent.observations(p);split=int(len(p)*.7)
    q,v=fit(p,s,split);old=incumbent.train(p,old_s,split)
    historical=compare(p,s,q,v,old,old_s,split,len(p))
    stress=compare(p,s,q,v,old,old_s,split,len(p),COST*2)
    historical.update({"status":"historical_diagnostic","cost_stress":stress,"historical_gate":qualifies(historical,stress),
                       "training_end":bars[split-1]["datetime"],"test_start":bars[split]["datetime"],"test_end":bars[-1]["datetime"],
                       "note":"Historical test may overlap earlier research; not prospective proof."})
    q,v=fit(p,s,len(p));old=incumbent.train(p,old_s,len(p))
    artifact={"version":VERSION,"q":q.tolist(),"vis":v.tolist(),"incumbent":old.tolist(),"context":bars[-WARM:],
              "trained_through":bars[-1]["datetime"],"training_hash":digest(bars),"seeds":list(SEEDS),"state_definition":"pooled 5/60-day trend and 20-day volatility, exposure"}
    return artifact,historical

def forward(artifact,bars,frozen_at,minimum_bars=FORWARD):
    """Evaluate a frozen spot-only policy. Short samples are NOT qualification."""
    if minimum_bars not in (2,FORWARD):raise ValueError("Invalid forward evaluation minimum")
    after=[b for b in bars if b["datetime"]>artifact["trained_through"]]
    future=[b for b in after if b["datetime"]>frozen_at[:10]]
    if len(future)<minimum_bars:return None
    future=future[:FORWARD]
    data=artifact["context"]+[b for b in after if b["datetime"]<=frozen_at[:10]]+future
    for a,b in zip(data,data[1:]):
        if not 0<(datetime.fromisoformat(b["datetime"])-datetime.fromisoformat(a["datetime"])).days<=7:
            return {"status":"interim_coverage_unknown" if len(future)<FORWARD else "coverage_unknown",
                    "steps":0,"new_bars":len(future),"required_bars":FORWARD,
                    "automatic_promotion":False}
    q=np.asarray(artifact["q"]);v=np.asarray(artifact["vis"]);old=np.asarray(artifact["incumbent"])
    if q.shape!=SHAPE or v.shape!=SHAPE or old.shape!=incumbent.SHAPE or not all(np.isfinite(x).all() for x in (q,v,old)) or (v<0).any():
        raise ValueError("Invalid frozen weights")
    p,s=features(data);old_s=incumbent.observations(p);start=len(data)-len(future)
    result=compare(p,s,q,v,old,old_s,start,len(data));stress=compare(p,s,q,v,old,old_s,start,len(data),COST*2)
    result.update({"status":("interim_not_qualification" if len(future)<FORWARD else
                               "review_required" if qualifies(result,stress) else "no_demonstrated_edge"),
                   "cost_stress":stress,"start":future[0]["datetime"],"end":future[-1]["datetime"],
                   "new_bars":len(future),"required_bars":FORWARD,"evaluation_hash":digest(future),
                   "research_selection":"pooled_v2_frozen_shadow_challenger",
                   "automatic_promotion":False,
                   "note":"Interim spot research is not independently qualified or evidence of live profitability."})
    return result

async def refresh():
    db=get_supabase();now=datetime.now(timezone.utc);asset="XAUUSD"
    try:
        bars=clean_bars(await get_stored_bars(asset),now)[-MAX:]
        if len(bars)<MIN:return {"state":"insufficient_history","asset_errors":{}}
        if (now.date()-datetime.fromisoformat(bars[-1]["datetime"]).date()).days>7:raise ValueError("Stale prices")
        rows=db.table("price_learning_cohorts").select("*").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(1).execute().data
        latest=rows[0] if rows else None
        if latest and latest["forward"] is None:
            report=await asyncio.to_thread(forward,latest["artifact"],bars,latest["frozen_at"],2)
            if report is None:
                return {"state":"collecting_forward","new_bars":0,"required_bars":FORWARD,"asset_errors":{}}
            if report["new_bars"]<FORWARD:
                # Frozen one-day snapshot. Never rewrite the frozen cohort's
                # final forward field with incomplete/overlapping evidence.
                progress={"asset":asset,"version":PROGRESS_VERSION,
                          "observation_date":bars[-1]["datetime"][:10],
                          "frozen_at":now.isoformat(),
                          "artifact":{"source_id":latest["id"],"research_only":True},
                          "historical":report}
                db.table("price_learning_cohorts").upsert(
                    progress,on_conflict="asset,version,observation_date",
                    ignore_duplicates=True).execute()
                clear_cache()
                return {"state":"collecting_forward","new_bars":report["new_bars"],
                        "required_bars":FORWARD,"asset_errors":{}}
            db.table("price_learning_cohorts").update(
                {"forward":report,"evaluated_at":now.isoformat()}
            ).eq("id",latest["id"]).is_("evaluated_at","null").execute()
        if latest and sum(b["datetime"]>latest["observation_date"] for b in bars)<RETRAIN:
            clear_cache();return {"state":"awaiting_new_observations","asset_errors":{}}
        artifact,historical=await asyncio.to_thread(cohort,bars)
        saved=db.table("price_learning_cohorts").upsert({"asset":asset,"version":VERSION,"observation_date":bars[-1]["datetime"],
            "frozen_at":datetime.now(timezone.utc).isoformat(),"artifact":artifact,"historical":historical},
            on_conflict="asset,version,observation_date",ignore_duplicates=True).execute()
        clear_cache()
        return {"state":"frozen","written":len(saved.data or []),"asset_errors":{}}
    except Exception as exc:
        return {"state":"failed","asset_errors":{"gold_risk_learning":type(exc).__name__}}
