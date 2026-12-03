"""Bounded discovery and true synchronized completed-bar Q research.
No promotion into the production price-first policy. One frozen cohort at a
time; prospective samples start strictly after freeze and are never reused
for selection of that artifact. Gap exposure is charged at the next observed close and blocks review.
"""
import asyncio
from datetime import datetime,timezone,timedelta
from bisect import bisect_right
from statistics import mean
import numpy as np
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.intraday_models_service import load_intraday,complete_buckets,patterns,MODELS
from app.services.advanced_ict_service import utc_time,INTERVAL
from app.services.continuous_learning_service import digest

VERSION="intraday-mtf-discovery-v1"
MIN_BARS=1200
MAX_BARS=2400
CONTEXT=480
FORWARD=320
RETRAIN=640
COST=.05
SHAPE=(3,3,3,2,3,3)
GRID=[{"model":model,"entry":entry,"stop_factor":stop,"target_r":r} for model in MODELS for entry in ("next_open","retrace") for stop in (1.,1.25) for r in (1.5,2.)]

def features(bars):
    hours=complete_buckets(bars,60);four=complete_buckets(bars,240)
    ends=[[utc_time(x["end"]) for x in group] for group in (hours,four)]
    states=[];gates=[]
    prices=np.asarray([b["close"] for b in bars],dtype=float)
    stamps=[utc_time(b["datetime"]) for b in bars]
    def trend(value,old,threshold):
        move=value/old-1
        return 2 if move>threshold else 0 if move<-threshold else 1
    for i,b in enumerate(bars):
        end=stamps[i]+INTERVAL
        indices=[bisect_right(e,end)-1 for e in ends]
        if i<20 or any(j<3 for j in indices) or stamps[i]-stamps[i-20]!=20*INTERVAL or any(end-ends[k][j]>timedelta(hours=8) for k,j in enumerate(indices)):
            states.append(None);gates.append(0);continue
        a,h=indices
        fast=trend(prices[i],prices[i-8],.001)
        mid=trend(hours[a]["close"],hours[a-3]["close"],.002)
        slow=trend(four[h]["close"],four[h-3]["close"],.003)
        vol=int(float(np.std(np.diff(np.log(prices[i-20:i+1]))))>=.001)
        states.append((fast,mid,slow,vol))
        gates.append(fast-1 if fast==mid==slow else 0)
    return prices,stamps,states,gates

def allowed(g):return (0,g) if g else (0,)
def action(q,s,p,g):
    if s is None:return 0
    return max(allowed(g),key=lambda a:(float(q[s+(p+1,a+1)]),a==0))

def train(data,end):
    prices,stamps,states,gates=data;q=np.zeros(SHAPE);rng=np.random.default_rng(42)
    for epoch in range(6):
        pos=0
        for i in range(end-1):
            if stamps[i+1]-stamps[i]!=INTERVAL:
                # No ordinary Q update on an unobserved execution interval.
                pos=0;continue
            terminal=i==end-2
            if states[i] is None:
                pos=0;continue
            permitted=allowed(gates[i])
            a=0 if terminal else int(rng.choice(permitted)) if rng.random()<.2 else action(q,states[i],pos,gates[i])
            reward=float(pos*(prices[i+1]/prices[i]-1)*100-COST*abs(a-pos))
            idx=states[i]+(pos+1,a+1)
            future=0 if terminal or states[i+1] is None else max(float(q[states[i+1]+(a+1,j+1)]) for j in allowed(gates[i+1]))
            q[idx]+=.08*(reward+.95*future-q[idx]);pos=a
    return q

def evaluate(data,q,start,end):
    prices,stamps,states,gates=data;pos=basepos=0;net=[];base=[];losses={};exposed=0;valid=0;gap_exposed=0;gap_intervals=0;baseline_gap_exposed=0
    for i in range(start,end-1):
        terminal=i==end-2
        # The action depends on the current state, not the next state.
        a=0 if terminal else action(q,states[i],pos,gates[i])
        b=0 if terminal or states[i] is None else gates[i]
        move=float((prices[i+1]/prices[i]-1)*100)
        gap=stamps[i+1]-stamps[i]!=INTERVAL
        if gap:
            # Model flattening at the next observed close, not an invented
            # fill before the gap. Charge gap movement and flag exposure.
            gap_intervals+=1;gap_exposed+=int(pos!=0);baseline_gap_exposed+=int(basepos!=0)
            a=b=0
        elif states[i] is not None:valid+=1
        r=pos*move-COST*abs(a-pos);baseline=basepos*move-COST*abs(b-basepos)
        net.append(r);base.append(baseline);exposed+=int(pos!=0 and not gap)
        if r<0:
            reason="gap_exposure" if gap and pos else "cost_drag" if pos*move>=0 else "high_volatility" if states[i] is not None and states[i][-1] else "adverse_move"
            losses[reason]=losses.get(reason,0)+1
        pos,basepos=a,b
    def dd(a):
        c=np.r_[0,np.cumsum(a)];return round(float(np.max(np.maximum.accumulate(c)-c)),4)
    return {"steps":len(net),"valid_steps":valid,"exposed_steps":exposed,"gap_intervals":gap_intervals,"gap_exposure_steps":gap_exposed,"baseline_gap_exposure_steps":baseline_gap_exposed,
            "candidate_mean_pct":round(mean(net),6) if net else None,"baseline_mean_pct":round(mean(base),6) if base else None,
            "candidate_drawdown_pct":dd(net),"baseline_drawdown_pct":dd(base),"loss_reasons":losses}

def discover(bars):
    # Cache pattern evaluations once per observed prefix, not once per rule.
    return {i:patterns(bars[max(0,i-95):i+1]) for i in range(23,len(bars))}

def simulate(bars,events,rule,start,end):
    pnl=[];reasons={};i=start;unresolved=0
    while i<end-13:
        match=next((p for p in events.get(i,[]) if p["model"]==rule["model"]),None)
        if not match:i+=1;continue
        side=match["side"];reference=match["entry"];risk=abs(reference-match["stop"])*rule["stop_factor"]
        if risk<=0:i+=1;continue
        stop=reference-side*risk;target=reference+side*risk*rule["target_r"]
        # Do not extrapolate beyond mapped price objective.
        if side*(target-match["target"])>0:i+=1;continue
        entry=None;exit_price=None;reason=None;last=i
        for j in range(i+1,min(i+13,end)):
            x=bars[j];last=j
            if utc_time(x["datetime"])-utc_time(bars[j-1]["datetime"])!=INTERVAL:
                reason="coverage_gap"
                if entry is not None:
                    exit_price=x["open"];unresolved+=1
                break
            if entry is None:
                if j>i+3:break
                if rule["entry"]=="next_open":entry=x["open"]
                else:
                    level=reference-side*.25*risk
                    if side*(x["open"]-stop)<=0 or side*(target-x["open"])<=0:reason="opening_gap";break
                    if not x["low"]<=level<=x["high"]:
                        invalid=(x["low"]<=stop or x["high"]>=target) if side==1 else (x["high"]>=stop or x["low"]<=target)
                        if invalid:reason="invalidated_before_entry";break
                        continue
                    entry=level
                    # Unknown ordering on a limit-fill candle: stop-first;
                    # do not credit any target until a later candle.
                    if (x["low"]<=stop if side==1 else x["high"]>=stop):exit_price=stop;reason="stop";break
                    continue
                if side*(entry-stop)<=0 or side*(target-entry)<=0:entry=None;reason="opening_gap";break
            hit_stop=x["low"]<=stop if side==1 else x["high"]>=stop
            hit_target=x["high"]>=target if side==1 else x["low"]<=target
            if hit_stop:exit_price=min(x["open"],stop) if side==1 else max(x["open"],stop);reason="stop";break
            if hit_target:exit_price=target;reason="target";break
            if j==i+12:exit_price=x["close"];reason="time_exit";break
        if entry is not None and exit_price is not None:
            pnl.append(side*(exit_price/entry-1)*100-2*COST)
        if reason:reasons[reason]=reasons.get(reason,0)+1
        i=max(i+1,last+1)
    return {"trades":len(pnl),"mean_net_pct":round(mean(pnl),6) if pnl else None,"net_sum_pct":round(sum(pnl),6),"unresolved":unresolved,"reasons":reasons}

def fit(bars):
    data=features(bars);split=int(len(bars)*.7)
    events=discover(bars)
    ranked=[{"rule":r,"result":simulate(bars,events,r,CONTEXT,split)} for r in GRID]
    ranked.sort(key=lambda x:(x["result"]["trades"]>=10,x["result"]["net_sum_pct"]),reverse=True)
    selected=next((x for x in ranked if x["result"]["trades"]>=10 and x["result"]["net_sum_pct"]>0 and not x["result"]["reasons"].get("coverage_gap")),None)
    q=train(data,split);historical=evaluate(data,q,split,len(bars))
    historical.update({"status":"historical_diagnostic","rules_tested":len(GRID),"development_leaders":ranked[:5],"selected_rule":selected,
       "rule_holdout":simulate(bars,events,selected["rule"],split,len(bars)) if selected else None,
       "training_bars":split,"holdout_bars":len(bars)-split,"valid_feature_bars":sum(s is not None for s in data[2])})
    artifact={"q":train(data,len(bars)).tolist(),"context":bars[-CONTEXT:],"rule":selected["rule"] if selected else None,"training_hash":digest(bars),"trained_through":bars[-1]["datetime"]}
    from app.services import proxy_signal_evidence as accuracy
    artifact["signal_evidence_version"]=accuracy.VERSION
    if selected:historical["signal_evidence"]=accuracy.measure(bars,events,selected["rule"],data,q,split,len(bars))
    return artifact,historical

def forward(artifact,bars,frozen):
    future=[b for b in bars if utc_time(b["datetime"])>utc_time(frozen) and utc_time(b["datetime"])>utc_time(artifact["trained_through"])]
    if len(future)<FORWARD:return None
    future=future[:FORWARD]
    bridge=[b for b in bars if utc_time(artifact["trained_through"])<utc_time(b["datetime"])<=utc_time(frozen)]
    data=artifact["context"]+bridge+future;start=len(data)-len(future)
    q=np.asarray(artifact["q"])
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid frozen model")
    result=evaluate(features(data),q,start,len(data))
    rule=artifact["rule"]
    result.update({"status":"review_required" if result["valid_steps"]>=100 and result["exposed_steps"]>=30 and result["gap_exposure_steps"]==0 and (result["candidate_mean_pct"] or 0)>max(0,result["baseline_mean_pct"] or 0) and result["candidate_drawdown_pct"]<=result["baseline_drawdown_pct"] else "no_demonstrated_edge",
                   "rule_result":simulate(data,discover(data),rule,start,len(data)) if rule else None,
                   "start":future[0]["datetime"],"end":future[-1]["datetime"],"evaluation_hash":digest(future)})
    if rule and artifact.get("signal_evidence_version"):
        from app.services import proxy_signal_evidence as accuracy
        if artifact["signal_evidence_version"]!=accuracy.VERSION:raise ValueError("Unknown signal evidence version")
        result["signal_evidence"]=accuracy.measure(data,discover(data),rule,features(data),q,start,len(data))
    return result

async def refresh(asset):
    db=get_supabase();now=datetime.now(timezone.utc)
    try:
        bars=await load_intraday(asset,MAX_BARS)
        if len(bars)<MIN_BARS:return {"state":"collecting_history","bars":len(bars),"required":MIN_BARS,"asset_errors":{}}
        rows=db.table("price_learning_cohorts").select("*").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(1).execute().data
        latest=rows[0] if rows else None
        if latest and latest["forward"] is None:
            result=await asyncio.to_thread(forward,latest["artifact"],bars,latest["frozen_at"])
            if result is None:return {"state":"collecting_forward","asset_errors":{}}
            db.table("price_learning_cohorts").update({"forward":result,"evaluated_at":now.isoformat()}).eq("id",latest["id"]).is_("evaluated_at","null").execute()
        if latest and sum(utc_time(b["datetime"])>utc_time(latest["artifact"]["trained_through"]) for b in bars)<RETRAIN:
            clear_cache();return {"state":"awaiting_new_bars","asset_errors":{}}
        if now-(utc_time(bars[-1]["datetime"])+INTERVAL)>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
        if latest and latest["observation_date"]==bars[-1]["datetime"][:10]:return {"state":"daily_freeze_limit","asset_errors":{}}
        artifact,historical=await asyncio.to_thread(fit,bars)
        if historical["valid_feature_bars"]<200:return {"state":"insufficient_aligned_timeframes","asset_errors":{}}
        db.table("price_learning_cohorts").upsert({"asset":asset,"version":VERSION,"observation_date":bars[-1]["datetime"][:10],"frozen_at":datetime.now(timezone.utc).isoformat(),"artifact":artifact,"historical":historical},on_conflict="asset,version,observation_date",ignore_duplicates=True).execute()
        clear_cache();return {"state":"frozen","asset_errors":{}}
    except Exception as exc:return {"state":"failed","asset_errors":{asset:type(exc).__name__}}

@ttl_cache(seconds=120)
async def report(asset):
    rows=get_supabase().table("price_learning_cohorts").select("id,observation_date,frozen_at,historical,forward").eq("asset",asset).eq("version",VERSION).order("observation_date",desc=True).limit(6).execute().data
    bars=await load_intraday(asset,MAX_BARS)
    return {"asset":asset,"version":VERSION,"bars":len(bars),"minimum_bars":MIN_BARS,"rules_tested":len(GRID),"forward_required":FORWARD,"history":rows,"automatic_promotion":False,"methodology":"15m, completed 1h and 4h UTC buckets; no incomplete aggregates. 48 fixed ICT-inspired rule variants; development selection, chronological diagnostic holdout and frozen post-freeze evaluation. Experimental price-only simulations, not broker fills. Session gaps end RL exposure; missing coverage may limit usable data. No production promotion."}
