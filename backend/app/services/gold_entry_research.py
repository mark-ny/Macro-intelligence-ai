"""Gold adaptive-entry research. Frozen policies, no broker orders.
Separate experimental cohort; no forced trades or changes to old policies.
"""
import asyncio
from collections import Counter
from math import isfinite
from statistics import mean
from datetime import timedelta
import numpy as np
from app.cache import clear_cache
from app.database import get_supabase
from app.services import gold_session_specialists as specialists, gold_broker_learning as engine, tickerall_service as feed
from app.services.continuous_learning_service import digest

VERSION="native-gold-adaptive-entry-v1"
PROGRESS_VERSION="native-gold-adaptive-progress-v1"
FORWARD=321
RETRAIN=640
HORIZON=12
# Predeclared execution variants, no targets beyond observed structure.
VARIANTS=("open","retrace")
THRESHOLDS=(0.,.025,.05)
LOCK=asyncio.Lock()

def observed_spread(b):
    """A valid recorded native bar spread, not a modeled cost fallback."""
    spread=b.get("spread")
    return (spread is not None and isfinite(spread) and spread>=0
            and isfinite(b["close"]) and b["close"]>0)

def spread_audit(frames):
    out={}
    for f,bars in frames.items():
        valid=[100*b["spread"]/b["close"] for b in bars if observed_spread(b)]
        out[f]={"bars":len(bars),"observed":len(valid),"missing":len(bars)-len(valid),
                "median_spread_pct":float(np.median(valid)) if valid else None}
    return out

def simulate(bars,i,p,end,variant,cost_factor=1.):
    if i+HORIZON>=end:return None
    side=p["side"];stop=p["stop"];target=p["target"];signal=p["entry"]
    entry=None;entry_cost=None;spread_known=0;spread_total=0
    # Limit is fixed at 25% retracement of the signal-to-stop distance.
    limit=signal-side*.25*abs(signal-stop)
    for j in range(i+1,i+HORIZON+1):
        b=bars[j]
        if feed.parse(b["datetime"])-feed.parse(bars[j-1]["datetime"])!=timedelta(minutes=15):
            return {"net":None,"r":None,"reason":"coverage_unknown","last":j,"spread_known":spread_known,"spread_total":spread_total}
        fresh=False
        if entry is None:
            opening=b["open"]
            if side*(opening-stop)<=0 or side*(target-opening)<=0:
                return {"net":None,"r":None,"reason":"opening_invalidation","last":j,"spread_known":0,"spread_total":0}
            if variant=="open":
                entry=opening
            else:
                if j>i+3:return {"net":None,"r":None,"reason":"unfilled","last":j,"spread_known":0,"spread_total":0}
                if side*(target-(b["high"] if side==1 else b["low"]))<=0 and not (b["low"]<=limit<=b["high"]):
                    return {"net":None,"r":None,"reason":"target_before_entry","last":j,"spread_known":0,"spread_total":0}
                if side*(opening-limit)<=0:entry=opening
                elif b["low"]<=limit<=b["high"]:entry=limit;fresh=True
                else:continue
            risk=side*(entry-stop)*100/entry
            upside=side*(target-entry)*100/entry
            base_cost=engine.cost(b)
            entry_cost=base_cost*cost_factor
            # Actual next-open/limit entry must have positive net target
            # and at least 1.25 reward-to-risk including conservative costs.
            if risk<=0 or (upside-2*base_cost)/(risk+2*base_cost)<1.25:
                return {"net":None,"r":None,"reason":"net_rr_rejected","last":j,"spread_known":0,"spread_total":0}
            spread_known=int(observed_spread(b));spread_total=1
        hit_stop=b["low"]<=stop if side==1 else b["high"]>=stop
        hit_target=b["high"]>=target if side==1 else b["low"]<=target
        if hit_stop:
            price=min(b["open"],stop) if side==1 else max(b["open"],stop);reason="stop"
        elif hit_target and not fresh:
            price=target;reason="target"
        elif j==i+HORIZON:
            price=b["close"];reason="time_exit"
        else:continue
        exit_cost=engine.cost(b)*cost_factor
        net=side*(price/entry-1)*100-entry_cost-exit_cost
        risk=side*(entry-stop)*100/entry+2*entry_cost
        return {"net":float(net),"r":float(net/risk),"reason":reason,"last":j,
                "spread_known":spread_known+int(observed_spread(b)),"spread_total":spread_total+1}
    return {"net":None,"r":None,"reason":"unfilled","last":i+HORIZON,"spread_known":0,"spread_total":0}

def keys(p,variant):
    model=p["model"];side=p["side"]
    return (f"{variant}|{model}",f"{variant}|{model}|{p['session']}",
            f"{variant}|{model}|{p['regime']}|{p['alignment']}",
            f"{variant}|{model}|{side}|{p['range_zone']}")

def learn(bars,items,start,end):
    tables={};reasons=Counter();last={};n=0
    for i,ps in sorted(items.items()):
        if not start<=i<end-HORIZON:continue
        for p in ps:
            for v in VARIANTS:
                key=(p["model"],v)
                if i<=last.get(key,-1):continue
                r=simulate(bars,i,p,end,v)
                if not r:continue
                last[key]=r["last"];reasons[v+"|"+r["reason"]]+=1
                if r["r"] is None:continue
                n+=1
                # R-multiple reward normalized by modeled entry risk.
                # Bound outliers for training; evaluation retains raw net P&L.
                reward=max(-4.,min(4.,r["r"]))
                for k in keys(p,v):
                    b=tables.setdefault(k,{"n":0,"r":0.,"wins":0,"losses":0})
                    b["n"]+=1;b["r"]+=reward;b["wins"]+=int(reward>0);b["losses"]+=int(reward<0)
    return tables,{"examples":n,"reasons":dict(reasons)}

def score(p,v,tables):
    ks=keys(p,v);root=tables.get(ks[0],{})
    if root.get("n",0)<8:return None
    prior=root["r"]/root["n"]
    # A consistently positive specific context may overcome an unprofitable
    # pooled strategy. Smaller contexts shrink toward the strategy prior.
    supported=[(b["r"]+4*prior)/(b["n"]+4) for k in ks[1:] if (b:=tables.get(k)) and b["n"]>=6]
    return float(mean(supported)) if supported else None

def pick(ps,tables,threshold,explore=False):
    candidates=[]
    for p in ps:
        for v in VARIANTS:
            s=score(p,v,tables)
            if explore:
                # Unfiltered research-only comparator. Never qualifies/promotes.
                if v=="open":candidates.append((p["rr"],p,v))
            elif s is not None and s>threshold:candidates.append((s,p,v))
    if not candidates:return None
    _,p,v=max(candidates,key=lambda x:(x[0],x[1]["rr"],x[2]))
    return p,v

def explain_abstention(ps,tables,threshold):
    """Causal decision-time diagnostics; never use future returns to pick."""
    options=[(p,v) for p in ps for v in VARIANTS]
    if not options:return None
    if all(tables.get(keys(p,v)[0],{}).get("n",0)<8 for p,v in options):
        return "insufficient_model_examples"
    scores=[score(p,v,tables) for p,v in options]
    supported=[s for s in scores if s is not None]
    if not supported:return "insufficient_context_examples"
    return "no_positive_contextual_edge" if max(supported)<=0 else "below_reward_threshold"

def evaluate(bars,items,tables,start,end,threshold,explore=False,cost_factor=1.):
    returns=[];r_values=[];reasons=Counter();sessions={};abstention_reasons=Counter()
    i=start;unknown=spread_known=spread_total=abstain=attempts=0
    while i+HORIZON<end:
        ps=items.get(i,[]);chosen=pick(ps,tables,threshold,explore)
        if not chosen:
            if ps:
                abstain+=1
                abstention_reasons[explain_abstention(ps,tables,threshold)]+=1
            i+=1;continue
        p,v=chosen;attempts+=1;r=simulate(bars,i,p,end,v,cost_factor)
        if not r:i+=1;continue
        reasons[r["reason"]]+=1;unknown+=int(r["reason"]=="coverage_unknown")
        spread_known+=r["spread_known"];spread_total+=r["spread_total"]
        if r["net"] is not None:
            returns.append(r["net"]);r_values.append(r["r"])
            b=sessions.setdefault(p["session"],{"trades":0,"net_pct":0.,"wins":0})
            b["trades"]+=1;b["net_pct"]+=r["net"];b["wins"]+=int(r["net"]>0)
        i=max(i+1,r["last"]+1)
    equity=np.r_[1.,np.cumprod(np.maximum(0,1+np.array(returns)/100))]
    gains=sum(x for x in returns if x>0);loss=-sum(x for x in returns if x<0)
    return {"trades":len(returns),"attempts":attempts,"abstained_setup_bars":abstain,"unknown":unknown,
            "mean_net_pct":mean(returns) if returns else None,"mean_r":mean(r_values) if r_values else None,
            "net_pct":sum(returns),"drawdown_pct":float(100*np.max(1-equity/np.maximum.accumulate(equity))),
            "profit_factor":gains/loss if loss else None,"win_rate":sum(x>0 for x in returns)/len(returns) if returns else None,
            "reasons":dict(reasons),"sessions":sessions,"abstention_reasons":dict(abstention_reasons),
            "spread_observed_fills":spread_known,"spread_total_fills":spread_total}

def choose_threshold(bars,items,end):
    # Two later, non-overlapping development folds. Each training prefix
    # ends before that fold; HORIZON embargo via learn/evaluate bounds.
    boundaries=(int(end*.5),int(end*.75),end);rows=[]
    for a,b in zip(boundaries,boundaries[1:]):
        tables,_=learn(bars,items,23,a)
        rows.append([evaluate(bars,items,tables,a,b,t) for t in THRESHOLDS])
    leaders=[]
    for k,t in enumerate(THRESHOLDS):
        folds=[r[k] for r in rows]
        eligible=all(f["trades"]>=5 and f["unknown"]==0 and f["net_pct"]>0 for f in folds)
        leaders.append({"threshold":t,"eligible":eligible,"folds":folds,"worst_net_pct":min(f["net_pct"] for f in folds)})
    valid=[r for r in leaders if r["eligible"]]
    # No fallback to a forced trade policy. Lowest threshold remains
    # diagnostic only when no candidate has demonstrated a stable edge.
    return max(valid,key=lambda r:r["worst_net_pct"])["threshold"] if valid else THRESHOLDS[0],leaders,bool(valid)

def compare(bars,items,tables,start,end,threshold,stable):
    c=evaluate(bars,items,tables,start,end,threshold);b=evaluate(bars,items,{},start,end,threshold,True)
    s=evaluate(bars,items,tables,start,end,threshold,False,2.)
    # Bar-level fallback costs are modeled, not proof of executable fills.
    # Even a positive research challenger must not qualify without measured
    # spreads for both entry and exit on every candidate fill.
    observed=c["spread_observed_fills"];total=c["spread_total_fills"]
    measured_costs=total>0 and observed==total
    gate=(stable and measured_costs and c["trades"]>=30 and not c["unknown"]
          and c["net_pct"]>max(0,b["net_pct"]) and c["drawdown_pct"]<=10
          and (c["profit_factor"] or 0)>1.5 and s["net_pct"]>0)
    return {"candidate":c,"incumbent":b,"incumbent_label":"unfiltered_open_research_comparator",
            "cost_stress":s,"execution_evidence":{
                "status":"observed_bar_spreads" if measured_costs else "fallback_costs_not_qualifying",
                "observed_fills":observed,"total_fills":total,
                "fallback_fills":total-observed,
                "note":"Bar-level spreads are observations, not proof of executable bid/ask quotes."
            },
            "status":"review_required" if gate else "no_demonstrated_edge","automatic_promotion":False}

def fit(frames,snapshots):
    bars=frames["M15"];items,_,coverage=specialists.events(frames,snapshots);split=int(len(bars)*.7)
    threshold,leaders,stable=choose_threshold(bars,items,split)
    tables,audit=learn(bars,items,23,split)
    historical=compare(bars,items,tables,split,len(bars),threshold,stable)
    full,training=learn(bars,items,23,len(bars))
    artifact={"version":VERSION,"tables":full,"threshold":threshold,"stable":stable,
              "context":{f:frames[f][-specialists.CONTEXT[f]:] for f in specialists.FRAMES},
              "trained_through":bars[-1]["datetime"],"training_hash":digest(frames)}
    artifact["weight_hash"]=digest({k:artifact[k] for k in ("tables","threshold","stable")})
    historical.update({"status":"historical_"+historical["status"],"development":audit,"training":training,
        "threshold":threshold,"development_stable":stable,"threshold_trials":leaders,"coverage":coverage,
        "spread_audit":spread_audit(frames),"frame_counts":{f:len(frames[f]) for f in frames},
        "test_start":bars[split]["datetime"],"test_end":bars[-1]["datetime"],"selection":"research_only"})
    return artifact,historical

def forward(artifact,frozen,snapshots,as_of):
    if digest({k:artifact[k] for k in ("tables","threshold","stable")})!=artifact["weight_hash"]:raise ValueError("FrozenWeightsChanged")
    merged={}
    for f,ctx in artifact["context"].items():
        merged[f]=ctx+engine.read(f,4800 if f=="M5" else 1200,ctx[-1]["datetime"],True) if ctx else []
    bars=merged["M15"];start=next((i for i,b in enumerate(bars) if feed.parse(b["datetime"])>feed.parse(frozen)),len(bars))
    count=min(FORWARD,len(bars)-start);end=start+count
    if count<=HORIZON:return {"status":"collecting_forward","new_bars":count,"required_bars":FORWARD,"automatic_promotion":False}
    merged["M15"]=bars[:end]
    items,_,coverage=specialists.events(merged,snapshots)
    r=compare(merged["M15"],items,artifact["tables"],start,end,artifact["threshold"],artifact["stable"])
    r.update({"status":r["status"] if count>=FORWARD else "interim_not_qualification",
              "new_bars":count,"required_bars":FORWARD,"as_of":feed.iso(as_of),"coverage":coverage,
              "spread_audit":spread_audit(merged),"start":bars[start]["datetime"],"end":bars[end-1]["datetime"],
              "evaluation_hash":digest(bars[start:end])})
    return r

async def refresh():
    if not feed.configured() or not engine.symbol():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            db=get_supabase();sym=engine.symbol();now=feed.now()
            def query(fields="*",version=VERSION):
                return db.table("broker_learning_cohorts").select(fields).eq("dataset",feed.dataset()).eq("symbol",sym).eq("version",version).order("frozen_at",desc=True)
            snapshots=await asyncio.to_thread(lambda:query("frozen_at,artifact",specialists.CONTEXT_VERSION).limit(120).execute().data)
            rows=await asyncio.to_thread(lambda:query().limit(1).execute().data);latest=rows[0] if rows else None
            if latest and latest["forward"] is None:
                r=await asyncio.to_thread(forward,latest["artifact"],latest["frozen_at"],snapshots,now)
                # Separate daily progress snapshots. Never write an incomplete
                # report into the frozen cohort's final forward result.
                progress={"dataset":feed.dataset(),"symbol":sym,"version":PROGRESS_VERSION,"observation_date":now.date().isoformat(),
                          "frozen_at":feed.iso(now),"artifact":{"source_id":latest["id"]},"historical":r}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert(progress,on_conflict="dataset,symbol,version,observation_date").execute())
                if r["new_bars"]<FORWARD:
                    clear_cache();return {"state":"collecting_forward","new_bars":r["new_bars"],"asset_errors":{}}
                await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").update({"forward":r,"evaluated_at":feed.iso(now)}).eq("id",latest["id"]).is_("evaluated_at","null").execute())
            frames=await asyncio.to_thread(lambda:{f:engine.read(f,n) for f,n in specialists.FRAMES.items()})
            bars=frames["M15"]
            if len(bars)<1200 or any(len(frames[f])<3 for f in specialists.FRAMES):return {"state":"collecting_history","asset_errors":{}}
            if now-feed.parse(bars[-1]["datetime"])>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
            if latest and (latest["observation_date"]==bars[-1]["datetime"][:10] or sum(b["datetime"]>latest["artifact"]["trained_through"] for b in bars)<RETRAIN):
                return {"state":"awaiting_new_bars","asset_errors":{}}
            artifact,historical=await asyncio.to_thread(fit,frames,snapshots)
            row={"dataset":feed.dataset(),"symbol":sym,"version":VERSION,"observation_date":bars[-1]["datetime"][:10],
                 "frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":historical}
            await asyncio.to_thread(lambda:db.table("broker_learning_cohorts").upsert(row,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            saved=await asyncio.to_thread(lambda:query("artifact").limit(1).execute().data)
            if not saved or saved[0]["artifact"]["weight_hash"]!=artifact["weight_hash"]:raise ValueError("ArtifactPersistenceMismatch")
            clear_cache();return {"state":"frozen_verified","asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"gold_adaptive_entry":type(exc).__name__}}
