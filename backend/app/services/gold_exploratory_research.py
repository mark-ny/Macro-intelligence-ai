"""Independent experimental RL and six-strategy replay.
No production signal policy reads this version; all returns are simulated.
"""
import asyncio
from collections import Counter
from datetime import timedelta
import numpy as np
from app.services import tickerall_service as feed,gold_broker_learning as engine
from app.services.intraday_learning_service import SHAPE,action,allowed
from app.services.intraday_models_service import MODELS,patterns
from app.services.gold_paper_feedback import regime,REGIMES
from app.services.continuous_learning_service import digest

VERSION="gold-exploratory-research-v1"
FORWARD=48
LOCK=asyncio.Lock()
ACTIONS=(-1,0,1)


def pick(q,s,p):
    return max(ACTIONS,key=lambda a:(float(q[s+(p+1,a+1)]),a==0)) if s is not None else 0


def train(data,bars,prior=None,*,restricted=False):
    """Explicit simulated close-to-next-close rewards for every action.
    Costs apply on position changes; no fabricated observation in a gap.
    """
    prices,stamps,states,gates=data
    q=np.zeros(SHAPE) if prior is None else np.asarray(prior,dtype=float).copy()
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid exploratory weights")
    count=0;seen=set()
    for epoch in range(4):
        for i in range(len(bars)-1):
            if states[i] is None or stamps[i+1]-stamps[i]!=timedelta(minutes=15):continue
            terminal=i==len(bars)-2 or states[i+1] is None or (i+2<len(bars) and stamps[i+2]-stamps[i+1]!=timedelta(minutes=15))
            move=float((prices[i+1]/prices[i]-1)*100)
            choices = allowed(gates[i]) if restricted else ACTIONS
            following = allowed(gates[i+1]) if restricted else ACTIONS
            for p in ACTIONS:
                for a in choices:
                    reward=a*move-engine.cost(bars[i])*abs(a-p)
                    if terminal:reward-=engine.cost(bars[i+1])*abs(a)
                    future=0 if terminal else max(float(q[states[i+1]+(a+1,j+1)]) for j in following)
                    idx=states[i]+(p+1,a+1)
                    q[idx]+=.06*(reward+.95*future-q[idx])
                    count+=1;seen.add(idx)
    return q,{"updates":count,"visited_cells":len(seen),"counterfactual_simulation":True}


def assess(data,bars,q,start,end,restricted=False):
    prices,stamps,states,gates=data
    p=0;net=[];counts=Counter();exposed=0;gaps=0
    for i in range(start,end-1):
        s=states[i]
        gap=stamps[i+1]-stamps[i]!=timedelta(minutes=15)
        if gap:
            if p:gaps+=1
            # No assumed fill across the missing interval. Report the
            # observed mark-to-market change and explicitly flag uncertainty.
            net.append(float(p*(prices[i+1]/prices[i]-1)*100-engine.cost(bars[i+1])*abs(p)))
            p=0;counts["coverage_gap"]+=1;continue
        a=action(q,s,p,gates[i]) if restricted else pick(q,s,p)
        if s is None:counts["missing_feature_coverage"]+=1
        elif restricted and not gates[i]:counts["alignment_gate_flat"]+=1
        elif a==0:counts["learned_flat_preference"]+=1
        else:counts["direction_selected"]+=1
        r=float(a*(prices[i+1]/prices[i]-1)*100-engine.cost(bars[i])*abs(a-p))
        if i==end-2 or states[i+1] is None:
            r-=engine.cost(bars[i+1])*abs(a);p=0
        else:p=a
        exposed+=int(a!=0);net.append(r)
    curve=np.r_[0,np.cumsum(net)]
    return {"steps":len(net),"exposed_steps":exposed,"decision_counts":dict(counts),
            "gap_exposure_steps":gaps,"net_sum_pct":round(float(sum(net)),6),
            "drawdown_pct":round(float(np.max(np.maximum.accumulate(curve)-curve)),6),
            "state":"unresolved_coverage" if gaps else "diagnostic_only",
            "real_orders":False,"automatic_promotion":False}


def strategy_replay(bars,data,start,end):
    """Fixed, independent strategy/regime sleeves; no best-rule promotion.
    Each sleeve uses only completed prefixes and a bounded 12-bar outcome.
    """
    states,gates=data[2:];events={r:{} for r in REGIMES[:4]}
    for i in range(max(23,start),end):
        if states[i] is None:continue
        name=regime(states[i],gates[i])
        proposals=patterns(bars[max(0,i-95):i+1])
        if proposals:events[name][i]=proposals
    output=[]
    for name,group in events.items():
        for model in MODELS:
            count=sum(p["model"]==model for ps in group.values() for p in ps)
            variants=[]
            for delay in (0,1):
                rule={"model":model,"stop_factor":1.,"target_r":1.5,"entry_delay_bars":delay}
                result=engine.simulate(bars,group,rule,start,end)
                variants.append({"entry_delay_bars":delay,**result,
                    "review_state":"unresolved" if result["unresolved"] else "research_only"})
            output.append({"model":model,"regime":name,"detected_patterns":count,"variants":variants})
    return output


def query():
    return engine.scoped("broker_learning_cohorts").select("*").eq("dataset",feed.dataset()).eq("symbol",engine.symbol()).eq("version",VERSION).order("frozen_at",desc=True)


def run():
    now=feed.now()
    latest=(query().limit(1).execute().data or [None])[0]
    if latest and latest["forward"] is None:
        a=latest["artifact"]
        if digest(a["q"])!=a["weight_hash"] or digest(a["baseline_q"])!=a["baseline_hash"]:raise ValueError("FrozenHashMismatch")
        frames={f:ctx+engine.read(f,600,ctx[-1]["datetime"],True) for f,ctx in a["context"].items()}
        bars=frames["M15"]
        start=next((i for i,b in enumerate(bars) if feed.parse(b["datetime"])>feed.parse(latest["frozen_at"])),len(bars))
        if len(bars)-start<FORWARD:return {"state":"collecting_forward","bars":len(bars)-start,"asset_errors":{}}
        end=start+FORWARD
        frames["M15"]=bars[:end];data=engine.features(frames)
        result={"candidate":assess(data,bars,np.asarray(a["q"]),start,end),
                "restricted_comparator":assess(data,bars,np.asarray(a["baseline_q"]),start,end,True),
                "strategies":strategy_replay(bars,data,start,end),"evaluation_hash":digest(bars[start:end]),
                "bars":FORWARD,"baseline_version":a.get("baseline_version"),"automatic_promotion":False,"real_orders":False}
        engine.scoped("broker_learning_cohorts").update({"forward":result,"evaluated_at":feed.iso(now)}).eq("id",latest["id"]).is_("evaluated_at","null").execute()
    if latest and latest["observation_date"]==now.date().isoformat():return {"state":"daily_frozen","asset_errors":{}}
    from app.services import gold_incremental_research as incremental
    baseline=(incremental.query().limit(1).execute().data or [None])[0] or (engine.cohorts().limit(1).execute().data or [None])[0]
    if not baseline:return {"state":"waiting_for_baseline","asset_errors":{}}
    frames=engine.load(480);bars=frames["M15"]
    if len(bars)<240 or not all(frames.values()) or now-feed.parse(bars[-1]["datetime"])>timedelta(minutes=30):return {"state":"awaiting_history","asset_errors":{}}
    data=engine.features(frames)
    if sum(x is not None for x in data[2])<100:return {"state":"insufficient_features","asset_errors":{}}
    if latest and sum(b["datetime"]>latest["artifact"]["trained_through"] for b in bars)<24:return {"state":"waiting_new_bars","asset_errors":{}}
    # Refit bounded rolling research window from scratch; no repeated warm-start
    # updates over the same data and no reuse of forward results for selection.
    q,audit=train(data,bars)
    base=baseline["artifact"]["q"]
    expected=baseline["artifact"].get("weight_hash") or baseline.get("historical",{}).get("learning_audit",{}).get("incumbent_weight_hash")
    if expected and digest(base)!=expected:raise ValueError("ComparatorHashMismatch")
    if np.asarray(base).shape!=SHAPE or not np.isfinite(np.asarray(base,dtype=float)).all():raise ValueError("InvalidComparator")
    artifact={"q":q.tolist(),"weight_hash":digest(q.tolist()),"baseline_q":base,"baseline_hash":digest(base),
        "baseline_version":baseline["version"],"baseline_id":baseline["id"],"trained_through":bars[-1]["datetime"],"context":{f:frames[f][-n:] for f,n in (("M15",160),("H1",80),("H4",40))}}
    historical={"state":"frozen_research_only","training":audit,"training_bars":len(bars),
        "strategies":strategy_replay(bars,data,96,len(bars)),
        "weight_hash":artifact["weight_hash"],"automatic_promotion":False,"real_orders":False,
        "methodology":"In-sample fixed sleeves; simulated costs, gap outcomes unresolved; no market edge inferred."}
    record={"dataset":feed.dataset(),"symbol":engine.symbol(),"version":VERSION,"observation_date":now.date().isoformat(),
        "frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":historical}
    engine.scoped("broker_learning_cohorts").upsert(record,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    saved=(query().eq("observation_date",record["observation_date"]).limit(1).execute().data or [None])[0]
    if not saved or digest(saved["artifact"]["q"])!=saved["artifact"]["weight_hash"]:raise RuntimeError("ExploratoryPersistenceMismatch")
    return {"state":"frozen_verified","asset_errors":{}}


async def refresh():
    if not feed.configured() or not engine.symbol():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:return await asyncio.to_thread(run)
        except Exception as exc:return {"state":"failed","asset_errors":{"gold_exploratory":type(exc).__name__}}


def report():
    rows=query().limit(3).execute().data or []
    return {"version":VERSION,"history":[{k:r[k] for k in ("frozen_at","historical","forward")} for r in rows],
        "automatic_promotion":False,"real_orders":False}
