"""Versioned offline curriculum and independent forward evidence gates.

Select a strategy only on the earlier development segment, then freeze
that choice and evaluate a later holdout. One immutable experiment per
asset/version; daily refresh cannot repeatedly tune against the holdout.
No live model promotion. Existing Q-learning remains a separate experiment.
"""
import asyncio
from datetime import datetime,timezone
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.ict_workspace_service import clean_bars,structure_events,gap_zones,rank_liquidity,range_map
from app.services.market_replay_service import simulate,thesis,WARMUP
from app.services.model_evidence_service import get_evidence
from app.services.rl_research_service import get_model as get_rl
from app.services.strategy_lab_service import STRATEGIES,metrics
from app.services import academy_intermarket as intermarket,continuous_learning_service as sequential
from app.services.continuous_learning_service import digest

MODEL="price-academy-v1"
MIN_HISTORY=800
MIN_TRADES=20
CURRICULUM=[
 ("Price foundations","Validated, chronologically ordered OHLC history"),
 ("Market structure","Confirmed swing breaks, with no future bars"),
 ("Liquidity","Mapped unswept price targets"),
 ("ICT arrays","Displacement and confirmed imbalance observations"),
 ("Multi-timeframe","Causal weekly/monthly evidence"),
 ("Intermarket","Historical matched peer observations; no backfill from current data"),
 ("Risk management","Costed, bounded paper simulation and recorded fills"),
 ("Strategy selection","Frozen selection on development data; independent later holdout"),
 ("Adaptive learning","Independent sequential Q-learning and prospective evidence"),
 ("Advanced research","Independent review of matured forward evidence")
]

def trade_summary(result):
    r=metrics(result["trades"])
    return {**{k:r[k] for k in ("closed","wins","losses","realized_equity","realized_drawdown_pct","profit_factor","loss_reasons")},
            "signals":result["signals"],"cancelled":result["cancelled"],"unresolved":result["unresolved"],
            "net_pnl_usd":round(result["equity"]-10000,2)}

def train_experiment(bars):
    n=len(bars)
    if n<MIN_HISTORY:raise ValueError("Insufficient history")
    split=int(n*.70)
    # Fixed simulations reserve the final ten bars for exits. The
    # development simulator never receives the holdout bars.
    development_bars=bars[:split]
    development_cache={}
    dev={s:trade_summary(simulate(development_bars,WARMUP-1,split,s,analysis_cache=development_cache)) for s in STRATEGIES}
    eligible=[s for s,r in dev.items() if r["closed"]>=MIN_TRADES and r["unresolved"]==0 and r["net_pnl_usd"]>0]
    chosen=max(eligible,key=lambda s:(dev[s]["net_pnl_usd"],-dev[s]["realized_drawdown_pct"],s)) if eligible else None
    # If no strategy meets training gate, do not search the holdout.
    test=trade_summary(simulate(bars,split,n,chosen)) if chosen else None
    # Skill observations are diagnostics on the development prefix only.
    prefix=bars[:split]
    events=structure_events(prefix[-180:])
    zones=gap_zones(prefix[-180:])
    targets=rank_liquidity(prefix[-180:],range_map(prefix[-180:]))
    tf=thesis(prefix).get("timeframes",{})
    return {"development":dev,"selected_strategy":chosen,"holdout":test,"train_end":bars[split-1]["datetime"],
            "holdout_start":bars[split]["datetime"],"holdout_end":bars[-1]["datetime"],
            "training_bars":split,"holdout_bars":n-split,
            "skills":{"validated_bars":n,"structure_events":len(events),"liquidity_targets":len(targets),
                      "arrays":len(zones),"strong_displacement":sum(bool((e["displacement"] or {}).get("strong")) for e in events),
                      "timeframes":tf},
            "holdout_gate":bool(test and test["closed"]>=MIN_TRADES and test["unresolved"]==0 and test["net_pnl_usd"]>0 and test["realized_drawdown_pct"]<=10),
            "methodology":"One frozen 70/30 chronological experiment. Three predefined risk-sized strategies compete on development data only. No historical macro or peer input; holdout never chooses the strategy. Flat cash is the zero-return hurdle, not a proof of advantage over other strategies. Unresolved positions are counted; no forced exit."}

async def refresh_academy(asset_filter=None):
    db=get_supabase();now=datetime.now(timezone.utc);written=0;errors={}
    if asset_filter is not None and asset_filter not in ASSET_SYMBOLS:raise ValueError("Unknown asset")
    for asset in ([asset_filter] if asset_filter else ASSET_SYMBOLS):
        try:
            existing=db.table("adaptive_model_runs").select("id").eq("asset",asset).eq("model_version",MODEL).limit(1).execute().data
            # Peer curriculum is independently frozen once adequate historical
            # alignment exists, regardless of the original price experiment.
            try:await refresh_intermarket(asset,db,now)
            except Exception as exc:errors[asset+"_intermarket"]=type(exc).__name__
            if existing:continue
            bars=clean_bars(await get_stored_bars(asset),now)[-1600:]
            if len(bars)<MIN_HISTORY:continue
            if (now.date()-datetime.fromisoformat(bars[-1]["datetime"]).date()).days>7:raise ValueError("Stale prices")
            result=await asyncio.to_thread(train_experiment,bars)
            saved=db.table("adaptive_model_runs").upsert({"asset":asset,"model_version":MODEL,"run_date":now.date().isoformat(),
                 "observation_date":bars[-1]["datetime"],"training_samples":result["training_bars"],"validation_samples":result["holdout_bars"],
                 "parameters":{"selected_strategy":result["selected_strategy"],"train_end":result["train_end"],"holdout_start":result["holdout_start"]},
                 "metrics":result,"forecast":"neutral","probability":None},on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute()
            written+=len(saved.data or [])
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"experiments_written":written,"asset_errors":errors}

def peer_rows(db,asset):
    from app.services.ict_workspace_service import PEERS
    out=[]
    for offset in range(0,1600,500):
        rows=db.table("ict_peer_prices").select("date,close").eq("asset",asset).eq("symbol",PEERS[asset]).order("date",desc=True).range(offset,min(offset+499,1599)).execute().data
        out.extend(rows)
        if len(rows)<500:break
    return out

def stored_intermarket(db,asset):
    rows=db.table("adaptive_model_runs").select("metrics").eq("asset",asset).eq("model_version",intermarket.VERSION).order("run_date").limit(1).execute().data
    return rows[0]["metrics"] if rows else None

async def refresh_intermarket(asset,db,now):
    if await asyncio.to_thread(stored_intermarket,db,asset):return
    bars=clean_bars(await get_stored_bars(asset),now)[-1600:]
    peers=await asyncio.to_thread(peer_rows,db,asset)
    result=await asyncio.to_thread(intermarket.fit,bars,peers)
    if result["state"]!="evaluated":return
    await asyncio.to_thread(lambda:db.table("adaptive_model_runs").upsert({"asset":asset,"model_version":intermarket.VERSION,"run_date":now.date().isoformat(),"observation_date":bars[-1]["datetime"],"training_samples":result["training_examples"],"validation_samples":result["holdout_examples"],"parameters":{"policy":result["policy"]},"metrics":result,"forecast":"neutral","probability":None},on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute())

def sequential_pass(report):
    return any((r.get("forward") or {}).get("status")=="review_required" and (r.get("forward") or {}).get("steps",0)>=30 and bool((r.get("forward") or {}).get("evaluation_hash")) for r in (report or {}).get("history",[]))

def curriculum(experiment,forward,rl,peer_count,peer=None,sequence=None,reviewed=False):
    s=(experiment or {}).get("skills",{})
    # These gates report observed capabilities, not a claim of mastery.
    raw=[
      (s.get("validated_bars",0)>=MIN_HISTORY,"At least 800 validated daily bars"),
      (s.get("structure_events",0)>0,"At least one causal confirmed break in development sample"),
      (s.get("liquidity_targets",0)>0,"At least one mapped target in development sample"),
      (s.get("arrays",0)>0 and s.get("strong_displacement",0)>0,"Observed confirmed arrays and strong displacement"),
      (all(s.get("timeframes",{}).get(k) is not None for k in ("weekly","monthly")),"Weekly and monthly coverage"),
      (bool(peer and peer.get("state")=="evaluated"),"Matched historical peer examples: "+str((peer or {}).get("examples",0))+" / "+str(intermarket.MIN_MATCHED)+"; frozen later holdout: "+str((peer or {}).get("holdout_examples",0))+"; stored peer observations: "+str(peer_count)),
      (bool(experiment and any(x["closed"]>=MIN_TRADES for x in experiment["development"].values())),"At least 20 completed costed development trades"),
      (bool(experiment and experiment["holdout_gate"]),"Frozen strategy passes holdout trade count, positive net return and drawdown gate"),
      (sequential_pass(sequence),"Matured sequential policy cohorts: "+str((sequence or {}).get("forward_cohorts",0))+"; forward steps: "+str((sequence or {}).get("forward_steps",0))+"; positive costed forward evidence and drawdown gate required"),
      (bool(reviewed and forward.get("status")=="review_required" and sequential_pass(sequence)),"Independent review required; primary forward windows "+str(forward.get("non_overlapping",0))+"/"+str(forward.get("minimum_windows",60))+"; review recorded: "+str(reviewed))
    ]
    stages=[];blocked=False
    for i,((name,goal),(passed,requirement)) in enumerate(zip(CURRICULUM,raw),1):
        status="passed" if passed and not blocked else "locked" if blocked else "in_progress"
        stages.append({"level":i,"name":name,"goal":goal,"status":status,"criterion_met":bool(passed),"requirement":requirement})
        if not passed:blocked=True
    return stages

@ttl_cache(seconds=300)
async def get_academy(asset):
    db=get_supabase()
    rows=db.table("adaptive_model_runs").select("asset,run_date,observation_date,metrics,training_samples,validation_samples").eq("asset",asset).eq("model_version",MODEL).order("run_date",desc=False).limit(1).execute().data
    snapshot=rows[0] if rows else None
    experiment=snapshot["metrics"] if snapshot else None
    forward=await get_evidence(asset)
    rl=await get_rl(asset)
    peers=await asyncio.to_thread(peer_rows,db,asset)
    peer=await asyncio.to_thread(stored_intermarket,db,asset)
    sequence=await sequential.get_learning(asset)
    reviewed=await asyncio.to_thread(review_status,db,asset,forward,sequence)
    stages=curriculum(experiment,forward,rl,len(peers),peer,sequence,reviewed)
    return {"asset":asset,"version":MODEL,"snapshot":snapshot,"stages":stages,
            "completed_levels":sum(s["status"]=="passed" for s in stages),"forward":forward,
            "rl":rl,"intermarket":peer,"sequential":{k:sequence.get(k) for k in ("forward_cohorts","forward_steps","prospective_bars_required")},"reviewed":reviewed,"automatic_promotion":False,"methodology":"Autonomous scheduled experiment and evidence-based curriculum gates. Later stages remain locked until earlier prerequisites pass. The experiment is frozen per version; additional unseen data and a new version are required to retune. No automatic live policy changes."}

REVIEW_VERSION="academy-independent-review-v1"
def evidence_fingerprint(forward,sequence):
    return digest({"forward":{k:forward.get(k) for k in ("model_version","non_overlapping","candidate_mean_net_pct","baseline_mean_net_pct","descriptive_lower_bound_pct","status")},"sequential":[{"id":r.get("id"),"hash":(r.get("forward") or {}).get("evaluation_hash")} for r in sequence.get("history",[]) if (r.get("forward") or {}).get("status")=="review_required"]})
def review_status(db,asset,forward,sequence):
    if forward.get("status")!="review_required" or not sequential_pass(sequence):return False
    rows=db.table("adaptive_model_runs").select("parameters").eq("asset",asset).eq("model_version",REVIEW_VERSION).order("run_date",desc=True).limit(1).execute().data
    return bool(rows and rows[0]["parameters"].get("evidence_hash")==evidence_fingerprint(forward,sequence))

async def record_review(asset,note):
    if len(note.strip())<20:raise ValueError("ReviewNoteRequired")
    report=await get_academy(asset)
    if report["completed_levels"]<9:raise ValueError("PriorAcademyGatesNotMet")
    forward=await get_evidence(asset);sequence=await sequential.get_learning(asset)
    if forward.get("status")!="review_required" or forward.get("non_overlapping",0)<forward.get("minimum_windows",60) or not sequential_pass(sequence):raise ValueError("IndependentEvidenceNotMatured")
    db=get_supabase();now=datetime.now(timezone.utc)
    result=await asyncio.to_thread(lambda:db.table("adaptive_model_runs").upsert({"asset":asset,"model_version":REVIEW_VERSION,"run_date":now.date().isoformat(),"observation_date":now.date().isoformat(),"training_samples":0,"validation_samples":forward["non_overlapping"],"parameters":{"evidence_hash":evidence_fingerprint(forward,sequence),"note":note.strip()},"metrics":{"reviewed":True,"automatic_promotion":False},"forecast":"neutral","probability":None},on_conflict="asset,model_version,run_date",ignore_duplicates=True).execute())
    clear_cache()
    return {"state":"review_recorded" if result.data else "already_reviewed_today","automatic_promotion":False}
