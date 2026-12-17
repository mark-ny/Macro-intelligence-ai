"""Native MT5 Gold research; separate dataset and frozen evidence.
No policy promotion and no broker orders. Historical spread is a bar-level
observation, not a reconstruction of executable bid/ask throughout the bar.
"""
import asyncio
from datetime import timedelta
from bisect import bisect_right
from collections import deque
from statistics import mean
import numpy as np
from app.config import get_settings
from app.database import get_supabase
from app.services import tickerall_service as feed
from app.services.broker_research_diagnostics import block_bootstrap
from app.services.intraday_models_service import patterns,MODELS
from app.services.intraday_learning_service import SHAPE,allowed,action
from app.services.continuous_learning_service import digest

VERSION="broker-native-gold-q-v1"
MIN=1200;MAX=2400;FUTURE=320;RETRAIN=640
LOCK=asyncio.Lock()
GRID=[{"model":m,"stop_factor":s,"target_r":r} for m in MODELS for s in (1.,1.25) for r in (1.5,2.)]
def symbol():
    return get_settings().tickerall_gold_symbol.strip()
def scoped(table):
    return get_supabase().table(table)
def read(frame,limit,after=None,ascending=False,instrument=None):
    instrument=instrument or symbol()
    if not feed.configured() or not instrument:return []
    if instrument not in feed.symbols():raise ValueError("Unconfigured instrument")
    rows=[]
    for off in range(0,limit,500):
        q=scoped("broker_candles").select("bar_start,open,high,low,close,spread").eq("dataset",feed.dataset()).eq("symbol",instrument).eq("timeframe",frame)
        if after:q=q.gt("bar_start",after)
        batch=q.order("bar_start",desc=not ascending).range(off,min(off+499,limit-1)).execute().data
        rows.extend(batch)
        if len(batch)<500:break
    now=feed.now()
    out=[]
    for r in rows:
        stamp=feed.parse(r["bar_start"])
        if stamp+timedelta(seconds=feed.FRAMES[frame])>now:continue
        b={"datetime":stamp.isoformat(),**{k:feed.finite(r[k]) for k in ("open","high","low","close")},"spread":None if r["spread"] is None else feed.finite(r["spread"])}
        if min(b[k] for k in ("open","high","low","close"))<=0 or not b["low"]<=min(b["open"],b["close"])<=max(b["open"],b["close"])<=b["high"]:raise ValueError("Invalid broker bar")
        out.append(b)
    return sorted(out,key=lambda b:b["datetime"])
def load(limit=MAX):
    return {"M15":read("M15",limit),"H1":read("H1",min(1500,limit)),"H4":read("H4",min(600,limit))}
def bucket(a,b,threshold):
    r=a/b-1
    return 2 if r>threshold else 0 if r<-threshold else 1
def features(frames):
    bars=frames["M15"];hours=frames["H1"];four=frames["H4"]
    stamps=[feed.parse(b["datetime"]) for b in bars]
    prices=np.asarray([b["close"] for b in bars],dtype=float)
    ends=[[feed.parse(x["datetime"])+timedelta(seconds=seconds) for x in group] for group,seconds in ((hours,3600),(four,14400))]
    states=[];gates=[]
    for i,t in enumerate(stamps):
        end=t+timedelta(minutes=15)
        h,k=[bisect_right(e,end)-1 for e in ends]
        valid=i>=20 and h>=3 and k>=3 and all(stamps[j]-stamps[j-1]==timedelta(minutes=15) for j in range(i-19,i+1))
        if valid:
            # Require actual native higher-frame continuity and recent close.
            valid=(all(ends[0][j]-ends[0][j-1]==timedelta(hours=1) for j in range(h-2,h+1)) and all(ends[1][j]-ends[1][j-1]==timedelta(hours=4) for j in range(k-2,k+1))
                and end-ends[0][h]<timedelta(hours=2) and end-ends[1][k]<timedelta(hours=5))
        if not valid:states.append(None);gates.append(0);continue
        a=bucket(prices[i],prices[i-8],.001);b=bucket(hours[h]["close"],hours[h-3]["close"],.002);c=bucket(four[k]["close"],four[k-3]["close"],.003)
        vol=int(float(np.std(np.diff(np.log(prices[i-20:i+1]))))>=.001)
        states.append((a,b,c,vol));gates.append(a-1 if a==b==c else 0)
    return prices,stamps,states,gates
def cost(b):
    # Full observed spread per turnover + 2.5bps allowance; missing spread
    # uses 5bps per turnover. No claim of exact historical commissions.
    return .05 if b.get("spread") is None else max(.05,100*b["spread"]/b["close"]+.025)
def qfit(data,bars,end):
    prices,stamps,states,gates=data;q=np.zeros(SHAPE);rng=np.random.default_rng(1906)
    for _ in range(6):
        pos=0
        for i in range(end-1):
            if states[i] is None or stamps[i+1]-stamps[i]!=timedelta(minutes=15):
                pos=0;continue
            terminal=i==end-2
            a=0 if terminal else int(rng.choice(allowed(gates[i]))) if rng.random()<.2 else action(q,states[i],pos,gates[i])
            r=float(pos*(prices[i+1]/prices[i]-1)*100-cost(bars[i+1])*abs(a-pos))
            idx=states[i]+(pos+1,a+1)
            future=0 if terminal or states[i+1] is None else max(float(q[states[i+1]+(a+1,j+1)]) for j in allowed(gates[i+1]))
            q[idx]+=.08*(r+.95*future-q[idx]);pos=a
    return q
def evaluate(data,bars,q,start,end):
    prices,stamps,states,gates=data;pos=base=0;returns=[];baseline=[];valid=exposed=gaps=0;losses={};observed=0
    for i in range(start,end-1):
        a=0 if i==end-2 else action(q,states[i],pos,gates[i])
        b=0 if i==end-2 or states[i] is None else gates[i]
        gap=stamps[i+1]-stamps[i]!=timedelta(minutes=15)
        if gap:gaps+=int(pos!=0);a=b=0
        elif states[i] is not None:valid+=1
        move=float((prices[i+1]/prices[i]-1)*100);c=cost(bars[i+1])
        r=pos*move-c*abs(a-pos);z=base*move-c*abs(b-base)
        returns.append(r);baseline.append(z);exposed+=int(pos!=0 and not gap);observed+=int(bars[i+1].get("spread") is not None)
        if r<0:
            why="gap_exposure" if gap and pos else "cost_drag" if pos*move>=0 else "adverse_high_volatility" if states[i] and states[i][-1] else "adverse_move"
            losses[why]=losses.get(why,0)+1
        pos,base=a,b
    def dd(v):
        x=np.r_[0,np.cumsum(v)];return round(float(np.max(np.maximum.accumulate(x)-x)),6)
    return {"steps":len(returns),"valid_steps":valid,"exposed_steps":exposed,"gap_exposure_steps":gaps,"spread_observed_steps":observed,
      "candidate_mean_pct":round(mean(returns),6) if returns else None,"baseline_mean_pct":round(mean(baseline),6) if baseline else None,
      "candidate_drawdown_pct":dd(returns),"baseline_drawdown_pct":dd(baseline),"loss_reasons":losses,
      "resampling":block_bootstrap(returns)}
REPLAY_VERSION="native-q-experience-replay-v1"
def replay_fit(data,bars,end,shape=SHAPE,prioritized=False):
    """Separate research challenger: bounded historical transition memory.

    Only the supplied prefix is used, including in the replay updates.
    Oversample observed negative rewards for research, not causal diagnosis.
    Gaps are charged at the next observed close, never an invented exit.
    """
    prices,stamps,states,gates=data;q=np.zeros(shape);rng=np.random.default_rng(15182)
    memory=deque(maxlen=512);adverse=deque(maxlen=256);regimes={};gaps=0;updates=0
    def td(item):
        idx,reward,next_state,next_pos,next_gate=item
        future=0 if next_state is None else max(float(q[next_state+(next_pos+1,j+1)]) for j in allowed(next_gate))
        return reward+.95*future-q[idx]
    def learn(item):
        nonlocal updates
        idx,reward,next_state,next_pos,next_gate=item
        future=0 if next_state is None else max(float(q[next_state+(next_pos+1,j+1)]) for j in allowed(next_gate))
        q[idx]+=.08*(reward+.95*future-q[idx]);updates+=1
    for _ in range(6):
        pos=0
        for i in range(end-1):
            state=states[i]
            gap=stamps[i+1]-stamps[i]!=timedelta(minutes=15)
            terminal=i==end-2 or gap or states[i+1] is None
            if state is None:
                pos=0
                continue
            a=0 if terminal else int(rng.choice(allowed(gates[i]))) if rng.random()<.2 else action(q,state,pos,gates[i])
            reward=float(pos*(prices[i+1]/prices[i]-1)*100-cost(bars[i+1])*abs(a-pos))
            gaps+=int(gap and pos!=0)
            item=(state+(pos+1,a+1),reward,None if terminal else states[i+1],a,gates[i+1])
            memory.append(item)
            if prioritized:
                key=(state[-1],gates[i]);regimes.setdefault(key,deque(maxlen=96)).append(item)
            if reward<0:adverse.append(item)
            learn(item)
            # Periodic tiny batches keep CPU/RAM bounded on free hosting.
            if i%16==0 and len(memory)>=16:
                sample=list(memory);bad=list(adverse)
                if prioritized:
                    # Small candidate tournaments prioritize large absolute TD
                    # error; a stratified regime sample retains older examples.
                    for _ in range(3):
                        choices=[sample[int(rng.integers(len(sample)))] for _ in range(4)]
                        learn(max(choices,key=lambda x:abs(td(x))))
                    keys=sorted(regimes);group=regimes[keys[int(rng.integers(len(keys)))]]
                    learn(group[int(rng.integers(len(group)))])
                else:
                    for _ in range(4):learn(sample[int(rng.integers(len(sample)))])
                for _ in range(min(2,len(bad))):learn(bad[int(rng.integers(len(bad)))])
            pos=a
    return q,{"version":REPLAY_VERSION,"memory_limit":512,"adverse_memory_limit":256,
        "training_updates":updates,"negative_buffer_count":len(adverse),"training_gap_exposures":gaps,
        "training_bars":end,"prioritized":prioritized,"retained_regimes":len(regimes),"selection":"fixed_challenger_not_promoted"}

def challenger_comparison(data,bars,q,incumbent,start,end,meta):
    result=evaluate(data,bars,q,start,end)
    # Equal sample and costs; neither holdout nor prospective result
    # automatically changes the incumbent or a production trading policy.
    eligible=(result["valid_steps"]>=100 and result["exposed_steps"]>=30 and result["gap_exposure_steps"]==0
        and (result["candidate_mean_pct"] or 0)>max(0,incumbent["candidate_mean_pct"] or 0,result["baseline_mean_pct"] or 0)
        and result["candidate_drawdown_pct"]<=incumbent["candidate_drawdown_pct"]
        and result["candidate_drawdown_pct"]<=result["baseline_drawdown_pct"])
    return {**result,"training":meta,"comparison":"review_only" if eligible else "no_demonstrated_improvement","automatic_promotion":False}

def event_map(bars,gates):
    return {i:[p for p in patterns(bars[max(0,i-95):i+1]) if p["side"]==gates[i]] for i in range(23,len(bars)) if gates[i]}
def simulate(bars,events,rule,start,end):
    pnl=[];reasons={};unresolved=0;i=start
    while i<end-13:
        p=next((x for x in events.get(i,[]) if x["model"]==rule["model"]),None)
        if not p:i+=1;continue
        side=p["side"];risk=abs(p["entry"]-p["stop"])*rule["stop_factor"]
        stop=p["entry"]-side*risk;target=p["entry"]+side*risk*rule["target_r"]
        if rule.get("adaptive_exit"):
            from app.services.native_adaptive_exits import levels
            plan=levels(bars,i,p)
            if not plan:i+=1;continue
            stop=plan["stop"];target=plan["target"];risk=abs(p["entry"]-stop)
        if risk<=0 or side*(target-p["target"])>0:i+=1;continue
        entry=None;exit_=None;reason="time_exit";last=i
        for j in range(i+1,i+13):
            x=bars[j];last=j
            if feed.parse(x["datetime"])-feed.parse(bars[j-1]["datetime"])!=timedelta(minutes=15):
                reason="coverage_gap"
                if entry is not None:exit_=x["open"];unresolved+=1
                break
            if entry is None and j<=i+rule.get("entry_delay_bars",0):
                # A waiting candle that touches either level invalidates the setup.
                if x["low"]<=min(stop,target) or x["high"]>=max(stop,target):reason="pre_entry_invalidation";break
                continue
            if entry is None:
                entry=x["open"]
                if side*(entry-stop)<=0 or side*(target-entry)<=0:entry=None;reason="opening_gap";break
                entrycost=cost(x)
            hit_stop=x["low"]<=stop if side==1 else x["high"]>=stop
            hit_target=x["high"]>=target if side==1 else x["low"]<=target
            if hit_stop:exit_=min(x["open"],stop) if side==1 else max(x["open"],stop);reason="stop";break
            if hit_target:exit_=target;reason="target";break
            if j==i+12:exit_=x["close"]
            # Optional research-only trailing variant: update AFTER this candle,
            # effective on next bar, never infer intrabar touch sequence.
            if rule.get("trailing_research") is True and side*(x["close"]-entry)>=risk:
                prior=bars[max(i+1,j-2):j+1]
                proposed=min(z["low"] for z in prior) if side==1 else max(z["high"] for z in prior)
                if side*(proposed-stop)>0 and side*(x["close"]-proposed)>0 and side*(target-proposed)>0:stop=proposed
        if entry is not None and exit_ is not None:pnl.append(side*(exit_/entry-1)*100-entrycost-cost(bars[last]))
        reasons[reason]=reasons.get(reason,0)+1;i=max(i+1,last+1)
    return {"trades":len(pnl),"net_sum_pct":round(sum(pnl),6),"mean_net_pct":round(mean(pnl),6) if pnl else None,"unresolved":unresolved,"loss_and_exit_reasons":reasons}
def evolve_rules(bars,events,development_end):
    """Bounded chronological stability selection; never select on holdout.
    Three disjoint development folds, each with a 12-bar outcome embargo.
    """
    first=96;span=(development_end-first)//3
    if span<50:return {"state":"insufficient_development","selected":None,"leaders":[]}
    folds=[(first+i*span,first+(i+1)*span) for i in range(3)]
    ranked=[]
    for rule in GRID:
        results=[simulate(bars,events,rule,a,b) for a,b in folds]
        trades=sum(x["trades"] for x in results)
        net=sum(x["net_sum_pct"] for x in results)
        eligible=trades>=12 and all(x["trades"]>=3 and x["net_sum_pct"]>0 and not x["unresolved"] for x in results)
        ranked.append({"rule":rule,"folds":results,"trades":trades,"net_sum_pct":round(net,6),"worst_fold_pct":min(x["net_sum_pct"] for x in results),"eligible":eligible})
    ranked.sort(key=lambda x:(x["eligible"],x["worst_fold_pct"],x["net_sum_pct"]),reverse=True)
    return {"state":"candidate_frozen_for_review" if ranked[0]["eligible"] else "no_stable_candidate","selected":ranked[0]["rule"] if ranked[0]["eligible"] else None,"leaders":ranked[:3],"folds":3,"automatic_promotion":False}

def exploratory_evolution(bars, data, split):
    """Separate offline discovery across regimes; never changes policy eligibility."""
    _, _, states, gates = data
    events = {}
    counts = {model: 0 for model in MODELS}
    aligned = {model: 0 for model in MODELS}
    for i in range(23, min(split, len(bars))):
        if states[i] is None:
            continue
        proposals = patterns(bars[max(0, i-95):i+1])
        if proposals:
            events[i] = proposals
        for p in proposals:
            counts[p["model"]] += 1
            if p["side"] == gates[i]:
                aligned[p["model"]] += 1
    discovery = evolve_rules(bars, events, split)
    # A development winner is diagnostic only, never used for entry or promotion.
    selected = discovery.get("selected")
    holdout = None
    if selected:
        future = {i: patterns(bars[max(0, i-95):i+1])
                  for i in range(split, len(bars)) if states[i] is not None}
        holdout = simulate(bars, future, selected, split, len(bars))
    return {**discovery, "mode": "all_regime_offline_discovery",
            "development_patterns": counts, "aligned_patterns": aligned,
            "holdout": holdout, "automatic_promotion": False, "real_orders": False}

def fit(frames,feature_fn=None):
    bars=frames["M15"];d=(feature_fn or features)(frames);split=int(len(bars)*.7)
    events=event_map(bars,d[3])
    ranked=[{"rule":r,"result":simulate(bars,events,r,96,split)} for r in GRID]
    ranked.sort(key=lambda r:(r["result"]["trades"]>=10 and not r["result"]["unresolved"],r["result"]["net_sum_pct"]),reverse=True)
    selected=next((r for r in ranked if r["result"]["trades"]>=10 and r["result"]["net_sum_pct"]>0 and not r["result"]["unresolved"]),None)
    evolution=evolve_rules(bars,events,split)
    q=qfit(d,bars,split);metrics=evaluate(d,bars,q,split,len(bars))
    metrics["strategy_evolution"]={**evolution,"holdout":simulate(bars,events,evolution["selected"],split,len(bars)) if evolution["selected"] else None}
    metrics["exploratory_evolution"]=exploratory_evolution(bars,d,split)
    replay_q,replay_meta=replay_fit(d,bars,split)
    metrics["experience_replay"]=challenger_comparison(d,bars,replay_q,metrics,split,len(bars),replay_meta)
    metrics.update({"training_bars":split,"holdout_bars":len(bars)-split,"valid_feature_bars":sum(x is not None for x in d[2]),
      "rules_tested":len(GRID),"development_leaders":ranked[:5],"selected_rule":selected,"rule_holdout":simulate(bars,events,selected["rule"],split,len(bars)) if selected else None,
      "status":"historical_diagnostic"})
    # Freeze exact context; only newer native frames may enter forward test.
    artifact={"q":qfit(d,bars,len(bars)).tolist(),"context":{"M15":bars[-480:],"H1":frames["H1"][-160:],"H4":frames["H4"][-80:]},"rule":selected["rule"] if selected else None,
      "trained_through":bars[-1]["datetime"],"training_hash":digest(frames)}
    artifact["evolved_rule"]=evolution["selected"]
    from app.services import regime_strategy
    artifact["regime_strategy"],metrics["regime_strategy"]=regime_strategy.fit(bars,events,d,split)
    if selected:
        from app.services import native_entry_timing
        timing,metrics["entry_timing"]=native_entry_timing.fit(bars,events,selected["rule"],split)
        if timing:artifact["entry_timing"]=timing
        from app.services.native_adaptive_exits import VERSION as exit_version
        adaptive={**selected["rule"],"adaptive_exit":exit_version}
        artifact["adaptive_exit_rule"]=adaptive
        metrics["adaptive_exit_challenger"]={"rule":adaptive,"holdout":simulate(bars,events,adaptive,split,len(bars)),"incumbent_holdout":metrics["rule_holdout"],"automatic_promotion":False}
    frozen_q,frozen_meta=replay_fit(d,bars,len(bars))
    artifact["experience_replay"]={"q":frozen_q.tolist(),"training":frozen_meta}
    metrics["learning_audit"]={"training_hash":artifact["training_hash"],"trained_through":artifact["trained_through"],
        "incumbent_weight_hash":digest(artifact["q"]),"replay_weight_hash":digest(frozen_q.tolist()),
        "incumbent_nonzero_weights":int(np.count_nonzero(np.asarray(artifact["q"]))),
        "replay_nonzero_weights":int(np.count_nonzero(frozen_q)),
        "replay_training_updates":frozen_meta["training_updates"],"trained_bars":len(bars)}
    return artifact,metrics
def forward(artifact,frozen,instrument=None):
    # Fetch the earliest later observations; no moving-window selection.
    merged={}
    for frame,ctx in artifact["context"].items():
        tail=(read(frame,1200,ctx[-1]["datetime"],True,instrument=instrument) if instrument else read(frame,1200,ctx[-1]["datetime"],True)) if ctx else []
        merged[frame]=ctx+tail
    bars=merged["M15"];start=next((i for i,b in enumerate(bars) if feed.parse(b["datetime"])>feed.parse(frozen)),len(bars))
    if len(bars)-start<FUTURE:return None
    end=start+FUTURE;merged["M15"]=bars[:end]
    q=np.asarray(artifact["q"],dtype=float)
    if q.shape!=SHAPE or not np.isfinite(q).all():raise ValueError("Invalid frozen artifact")
    d=features(merged);r=evaluate(d,merged["M15"],q,start,end)
    rule=artifact["rule"];r.update({"status":"review_required" if r["valid_steps"]>=100 and r["exposed_steps"]>=30 and r["gap_exposure_steps"]==0 and (r["candidate_mean_pct"] or 0)>max(0,r["baseline_mean_pct"] or 0) and r["candidate_drawdown_pct"]<=r["baseline_drawdown_pct"] else "no_demonstrated_edge",
      "rule_result":simulate(merged["M15"],event_map(merged["M15"],d[3]),rule,start,end) if rule else None,
      "start":bars[start]["datetime"],"end":bars[end-1]["datetime"],"evaluation_hash":digest(merged["M15"][start:end])})
    if artifact.get("regime_strategy"):
        from app.services import regime_strategy
        r["regime_strategy"]=regime_strategy.forward(artifact["regime_strategy"],merged["M15"],event_map(merged["M15"],d[3]),d,rule,start,end)
    if artifact.get("entry_timing"):
        from app.services import native_entry_timing
        r["entry_timing"]=native_entry_timing.compare(artifact["entry_timing"],merged["M15"],event_map(merged["M15"],d[3]),start,end)
    if artifact.get("adaptive_exit_rule"):
        adaptive=simulate(merged["M15"],event_map(merged["M15"],d[3]),artifact["adaptive_exit_rule"],start,end)
        base=r["rule_result"]
        r["adaptive_exit_challenger"]={"rule":artifact["adaptive_exit_rule"],"forward":adaptive,"incumbent":base,"state":"review_only" if base and adaptive["trades"]>=10 and base["trades"]>=10 and not adaptive["unresolved"] and not base["unresolved"] and adaptive["net_sum_pct"]>max(0,base["net_sum_pct"]) else "no_demonstrated_edge","automatic_promotion":False}
    if artifact.get("evolved_rule"):
        result=simulate(merged["M15"],event_map(merged["M15"],d[3]),artifact["evolved_rule"],start,end)
        r["strategy_evolution"]={"rule":artifact["evolved_rule"],"forward":result,"state":"review_only" if result["trades"]>=10 and result["net_sum_pct"]>0 and not result["unresolved"] else "no_demonstrated_edge","automatic_promotion":False}
    challenger=artifact.get("experience_replay")
    if challenger:
        cq=np.asarray(challenger["q"],dtype=float)
        if cq.shape!=SHAPE or not np.isfinite(cq).all() or challenger["training"].get("version")!=REPLAY_VERSION:raise ValueError("Invalid frozen replay challenger")
        r["experience_replay"]=challenger_comparison(d,merged["M15"],cq,r,start,end,challenger["training"])
    if artifact.get("retention_challenger"):
        from app.services import native_retention
        r["retention_challenger"]=native_retention.compare(d,merged["M15"],artifact["retention_challenger"],r,start,end)
    return r
def cohorts(fields="*"):
    return scoped("broker_learning_cohorts").select(fields).eq("dataset",feed.dataset()).eq("symbol",symbol()).eq("version",VERSION).order("observation_date",desc=True)
async def _refresh():
    if not feed.configured() or not symbol():return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            frames=await asyncio.to_thread(load);bars=frames["M15"]
            if len(bars)<MIN or len(frames["H1"])<24 or len(frames["H4"])<12:return {"state":"collecting_history","counts":{k:len(v) for k,v in frames.items()},"required_m15":MIN,"asset_errors":{}}
            if feed.now()-feed.parse(bars[-1]["datetime"])>timedelta(days=4):return {"state":"stale_history","asset_errors":{}}
            rows=await asyncio.to_thread(lambda:cohorts().limit(1).execute().data);latest=rows[0] if rows else None
            if latest and latest["forward"] is None:
                result=await asyncio.to_thread(forward,latest["artifact"],latest["frozen_at"])
                if result is None:return {"state":"collecting_forward","asset_errors":{}}
                await asyncio.to_thread(lambda:scoped("broker_learning_cohorts").update({"forward":result,"evaluated_at":feed.iso(feed.now())}).eq("id",latest["id"]).is_("evaluated_at","null").execute())
            if latest and (sum(b["datetime"]>latest["artifact"]["trained_through"] for b in bars)<RETRAIN or latest["observation_date"]==bars[-1]["datetime"][:10]):return {"state":"awaiting_new_bars","asset_errors":{}}
            artifact,historical=await asyncio.to_thread(fit,frames)
            if historical["valid_feature_bars"]<200 or historical["valid_steps"]<50:return {"state":"insufficient_aligned_coverage","asset_errors":{}}
            audit=historical["learning_audit"]
            if latest:
                previous=latest["artifact"]
                audit["previous_training_hash"]=previous.get("training_hash")
                audit["new_training_data"]=audit["training_hash"]!=previous.get("training_hash")
                audit["incumbent_weights_changed"]=audit["incumbent_weight_hash"]!=digest(previous["q"])
                prior_replay=previous.get("experience_replay")
                audit["replay_weights_changed"]=audit["replay_weight_hash"]!=digest(prior_replay["q"]) if prior_replay else None
            from app.services import native_retention
            retained=await asyncio.to_thread(native_retention.fit,frames,features,latest)
            if retained:
                artifact["retention_challenger"]=retained
                historical["retention_challenger"]={k:v for k,v in retained.items() if k!="q"}
            from app.services import gold_paper_feedback as feedback
            cutoff=feed.now()
            learned=await asyncio.to_thread(feedback.load,symbol(),cutoff)
            artifact["paper_feedback"]=learned
            historical["paper_feedback"]={k:v for k,v in learned.items() if k!="buckets"}
            historical["paper_feedback"]["context_count"]=len(learned["buckets"])
            from app.services import gold_specialists as specialists
            examples=await asyncio.to_thread(lambda:scoped("broker_paper_journal").select("event_id,event_at,kind,payload").eq("dataset",feed.dataset()).eq("symbol",symbol()).in_("kind",["closed","coverage_unknown"]).lte("event_at",feed.iso(cutoff)).order("event_at",desc=True).limit(500).execute().data)
            expert=await asyncio.to_thread(specialists.fit,examples,cutoff)
            artifact["specialists"]=expert
            historical["specialists"]={k:v for k,v in expert.items() if k!="tables"}
            row={"dataset":feed.dataset(),"symbol":symbol(),"version":VERSION,"observation_date":bars[-1]["datetime"][:10],"frozen_at":feed.iso(feed.now()),"artifact":artifact,"historical":historical}
            await asyncio.to_thread(lambda:scoped("broker_learning_cohorts").upsert(row,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute())
            saved=await asyncio.to_thread(lambda:cohorts("artifact,historical").eq("observation_date",row["observation_date"]).limit(1).execute().data)
            if not saved:raise RuntimeError("ModelPersistenceMissing")
            actual=saved[0]["artifact"];persisted=saved[0]["historical"]["learning_audit"]
            if digest(actual["q"])!=persisted["incumbent_weight_hash"] or digest(actual["experience_replay"]["q"])!=persisted["replay_weight_hash"]:raise RuntimeError("ModelPersistenceHashMismatch")
            memory=actual.get("retention_challenger")
            if memory and digest(memory["q"])!=memory["weight_hash"]:raise RuntimeError("RetentionPersistenceHashMismatch")
            if persisted["incumbent_nonzero_weights"]==0 or persisted["replay_nonzero_weights"]==0:return {"state":"frozen_no_nonzero_weights","audit":persisted,"asset_errors":{}}
            return {"state":"frozen_verified","audit":persisted,"asset_errors":{}}
        except Exception as exc:return {"state":"failed","asset_errors":{"gold_broker_learning":type(exc).__name__}}
def report():
    if not feed.configured() or not symbol():return {"state":"disabled","counts":{},"history":[],"required_m15":MIN}
    counts={}
    for frame in ("M15","H1","H4"):
        counts[frame]=scoped("broker_candles").select("bar_start",count="exact").eq("dataset",feed.dataset()).eq("symbol",symbol()).eq("timeframe",frame).limit(1).execute().count or 0
    rows=cohorts("id,observation_date,frozen_at,historical,forward").limit(5).execute().data
    from app.services import gold_incremental_research as incremental
    from app.services import gold_exploratory_research as exploratory
    return {"exploratory_research":exploratory.report(),"incremental_research":incremental.report(),"state":"ready" if rows else "collecting_history","symbol":symbol(),"counts":counts,"required_m15":MIN,"rules_tested":len(GRID),"forward_required":FUTURE,"history":rows,"automatic_promotion":False,
      "methodology":"Native M15/H1/H4 completed bars. 24 fixed rule variants. Full bar spread plus allowance per turnover when known, 5bps floor/fallback. Frozen prospective test; no real fills or production promotion."}

async def refresh():
    result=await _refresh()
    from app.services.gold_session_specialists import refresh as refresh_specialists
    specialist=await refresh_specialists()
    result["session_specialists"]=specialist
    from app.services.gold_entry_research import refresh as refresh_entry
    entry=await refresh_entry()
    result["adaptive_entry"]=entry
    from app.services.gold_incremental_research import refresh as refresh_incremental
    incremental=await refresh_incremental()
    result["incremental_research"]=incremental
    from app.services.gold_exploratory_research import refresh as refresh_exploratory
    exploratory=await refresh_exploratory()
    result["exploratory_research"]=exploratory
    result["asset_errors"]={**result.get("asset_errors",{}),**specialist.get("asset_errors",{}),**entry.get("asset_errors",{}),**incremental.get("asset_errors",{}),**exploratory.get("asset_errors",{})}
    return result
