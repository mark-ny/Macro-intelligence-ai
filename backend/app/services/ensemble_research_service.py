"""Immutable prospective challengers; the production rules engine remains champion."""
from datetime import datetime,timezone,timedelta
from statistics import mean
import numpy as np
from app.cache import ttl_cache,clear_cache
from app.database import get_supabase
from app.services import ai_decision_service as champion,calibrated_model_service as calibrated,model_evidence_service as evidence
from app.services import institutional_macro_service as institutional
from app.services.macro_indicators_service import get_indicators
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars,resample_bars
from app.services.history_service import grade_decision
from app.services.intermediate_service import _bias_from_bars

LEGACY_MODELS=("regime-weighted-macro-v1","multitimeframe-momentum-v1","calibrated-price-forward-v1","guarded-consensus-v1")
REGIME="regime-weighted-price-v2"
MOMENTUM="multitimeframe-momentum-v2"
CALIBRATED="calibrated-price-forward-v2"
ENSEMBLE="guarded-price-consensus-v2"
MODELS=(REGIME,MOMENTUM,CALIBRATED,ENSEMBLE)
SIDES={"short":-1,"neutral":0,"long":1}

def sign(v,band):
    return 1 if v>band else -1 if v<-band else 0

def price_regime(prices):
    p=np.asarray(prices,dtype=float)
    if len(p)<61 or not np.isfinite(p).all() or (p<=0).any():return "unknown"
    r=np.diff(np.log(p[-61:]));vol=float(np.std(r[-20:]));historic=float(np.std(r))
    if historic>0 and vol>1.5*historic:return "volatile"
    move=float(p[-1]/p[-21]-1)
    efficiency=abs(float(np.sum(r[-20:])))/max(float(np.sum(np.abs(r[-20:]))),1e-12)
    return "trending_up" if move>.02 and efficiency>.35 else "trending_down" if move<-.02 and efficiency>.35 else "ranging"

def timeframe_factors(bars,intraday,now):
    factors={}
    for name,period in (("daily","1D"),("weekly","1W"),("monthly","1M")):
        data=resample_bars(bars,period)
        if period!="1D":data=data[:-1]
        factors[name]={"bullish":1,"bearish":-1,"neutral":0}.get(_bias_from_bars(data[-120:])[0]) if len(data)>=7 else None
    factors["intraday"]=None
    if len(intraday)>=16:
        recent=sorted(intraday,key=lambda b:b["bar_start"])[-16:]
        stamps=[datetime.fromisoformat(b["bar_start"].replace("Z","+00:00")) for b in recent]
        if timedelta(minutes=15)<=now-stamps[-1]<=timedelta(hours=4) and all(b-a==timedelta(minutes=15) for a,b in zip(stamps,stamps[1:])):
            a,b=float(recent[0]["close"]),float(recent[-1]["close"])
            if a>0 and b>0:factors["intraday"]=sign(b/a-1,.002)
    return factors

def weighted(factors,weights):
    available={k:v for k,v in factors.items() if k in weights and v in (-1,0,1)}
    total=sum(weights.values())
    coverage=sum(weights[k] for k in available)/total
    contributions={k:round(weights[k]*available[k]/total,4) if k in available else None for k in weights}
    score=max(-1,min(1,round(sum(v for v in contributions.values() if v is not None),4)))
    return {"score":score,"coverage":round(coverage,4),"contributions":contributions,"weights":weights,
            "decision":"long" if coverage>=.65 and score>=.3 else "short" if coverage>=.65 and score<=-.3 else "neutral"}

def dynamic_weights(asset,regime,risk):
    w={"real_yields":2,"dollar":2 if asset=="XAUUSD" else 1,"liquidity":1,"daily":2,"weekly":1.5,"monthly":1,"intraday":.5}
    if asset=="NQ":w.update({"financial_conditions":1.5,"credit":1,"volatility":1})
    if regime.startswith("trending"):w["daily"]*=1.5;w["weekly"]*=1.5
    if regime=="volatile" or risk=="risk_off":
        w["intraday"]*=.5;w["real_yields"]*=1.5
        if asset=="NQ":w["credit"]*=1.5;w["financial_conditions"]*=1.5
    return w

def aligned_returns(rows):
    valid=sorted((r for r in rows if r.get("evaluated_at") and r.get("entry_date") and r.get("exit_date") and r.get("pnl_pct") is not None and r.get("baseline_pnl_pct") is not None),key=lambda r:(r["generated_at"],r["id"]))
    selected=[];last=None
    for r in valid:
        if last and (r["generated_at"][:10]<last or r["entry_date"]<=last):continue
        a=float(r["pnl_pct"])-(.1 if r["decision"]!="neutral" else 0)
        b=float(r["baseline_pnl_pct"])-(.1 if r["baseline_decision"]!="neutral" else 0)
        selected.append((a,b));last=r["exit_date"]
    return selected

def drift(rows):
    v=aligned_returns(rows)
    if len(v)<60:return {"status":"insufficient_evidence","windows":len(v),"recent_edge_pct":None,"prior_edge_pct":None}
    recent=mean(a-b for a,b in v[-20:]);prior=mean(a-b for a,b in v[-60:-20])
    return {"status":"deteriorating" if recent<0 and prior-recent>=.10 else "stable","windows":len(v),
            "recent_edge_pct":round(recent,4),"prior_edge_pct":round(prior,4)}

def consensus(votes,regime,risk,drift_state):
    active=[SIDES[v] for v in votes.values() if v in SIDES]
    score=mean(active) if active else 0
    enough=len(active)>=2 and (active.count(1)>=2 or active.count(-1)>=2)
    blocked=regime in {"unknown","volatile"} or risk=="unknown" or drift_state=="deteriorating"
    direction="long" if enough and not blocked and score>=.6 else "short" if enough and not blocked and score<=-.6 else "neutral"
    return {"score":round(score,4),"coverage":round(len(active)/3,4),"decision":direction,
            "guard":"abstain_on_drift_or_regime" if blocked else "require_two_agreeing_votes"}

def price_gate(decision,primary):
    # Macro context and independent classifiers cannot manufacture an
    # actionable direction against the confirmed price-first policy.
    return decision if primary in ("long","short") and decision==primary else "neutral"

def price_consensus(primary,momentum,calibrated_vote,regime,drift_state):
    if primary not in ("long","short"):
        return {"decision":"neutral","score":0,"coverage":0,"guard":"no_confirmed_price_setup"}
    active=[v for v in (momentum,calibrated_vote) if v in SIDES]
    coverage=(1+len(active))/3
    if drift_state=="deteriorating" or regime in {"unknown","volatile"}:
        return {"decision":"neutral","score":0,"coverage":round(coverage,4),"guard":"price_regime_or_drift"}
    # A macro vote is deliberately not an argument. Price momentum must
    # confirm; a historically eligible opposing price classifier can abstain.
    ok=momentum==primary and calibrated_vote not in (("short",) if primary=="long" else ("long",))
    return {"decision":primary if ok else "neutral","score":float(SIDES[primary]) if ok else 0,"coverage":round(coverage,4),
            "guard":"confirmed_price_consensus" if ok else "price_confirmation_conflict"}

def load_rows(db,asset,version):
    q=db.table("research_forecasts").select("*").eq("asset",asset).eq("model_version",version).order("generated_at").order("id")
    rows=[];offset=0
    while True:
        batch=q.range(offset,offset+499).execute().data;rows.extend(batch)
        if len(batch)<500:break
        offset+=500
    return rows

def compare_models(rows_by_model):
    if not rows_by_model:return {"common_windows":0,"models":[]}
    indexed={}
    for name,rows in rows_by_model.items():
        indexed[name]={(r["generated_at"][:10],r["entry_date"],r["exit_date"],r["baseline_decision"]):r for r in rows if r.get("evaluated_at") and r.get("entry_date") and r.get("exit_date") and r.get("pnl_pct") is not None and r.get("baseline_pnl_pct") is not None}
    common=sorted(set.intersection(*(set(v) for v in indexed.values())))
    selected=[];last=None
    for key in common:
        if last and (key[0]<last or key[1]<=last):continue
        selected.append(key);last=key[2]
    result=[]
    for name,idx in indexed.items():
        pairs=aligned_returns([idx[k] for k in selected])
        result.append({"model_version":name,"mean_net_pct":round(mean(a for a,b in pairs),4) if pairs else None,
                       "champion_mean_net_pct":round(mean(b for a,b in pairs),4) if pairs else None,
                       "mean_edge_pct":round(mean(a-b for a,b in pairs),4) if pairs else None})
    return {"common_windows":len(selected),"models":result}

async def refresh_ensemble():
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat();stored=evaluated=0;errors={}
    try:macro=await institutional.get_institutional()
    except Exception:macro={"financial_regime":"unknown","inflation_regime":"unknown","liquidity_breadth":{"covered":0,"expanding":0,"contracting":0},"checked_at":None}
    try:indicators={r["series"]:r for r in (await get_indicators())["indicators"]}
    except Exception:indicators={}
    for asset in ASSET_SYMBOLS:
        try:
            bars=sorted((b for b in await get_stored_bars(asset) if b["datetime"][:10]<today),key=lambda b:b["datetime"])
            if not bars:raise ValueError("No bars")
            obs=bars[-1]["datetime"][:10]
            existing={version:load_rows(db,asset,version) for version in (*MODELS,*LEGACY_MODELS)}
            for rows in existing.values():
                for row in rows:
                    if row.get("evaluated_at"):continue
                    generated=datetime.fromisoformat(row["generated_at"].replace("Z","+00:00"))
                    if bars[0]["datetime"][:10]>generated.date().isoformat():continue
                    a=grade_decision(bars,generated,row["decision"],as_of=now);b=grade_decision(bars,generated,row["baseline_decision"],as_of=now)
                    if a is None or b is None:continue
                    update={"outcome":a["outcome"],"pnl_pct":a["pnl_pct"],"baseline_pnl_pct":b["pnl_pct"],"entry_date":a["entry_date"],"exit_date":a["exit_date"],"evaluated_at":now.isoformat()}
                    db.table("research_forecasts").update(update).eq("id",row["id"]).is_("evaluated_at","null").execute()
                    row.update(update);evaluated+=1
            if all(any(r["observation_date"]==obs for r in existing[v]) for v in MODELS):continue
            base=await champion.get_latest_decision(asset)
            if not base or base["created_at"][:10]!=today or (now.date()-datetime.fromisoformat(obs).date()).days>7:raise ValueError("Missing fresh champion or market")
            primary_detail=base.get("contributing_factors") or {}
            if primary_detail.get("model_version")!="price-action-first-v1" or primary_detail.get("observation_date")!=obs:raise ValueError("Fresh price-first policy required")
            primary=base["decision"]
            regime=price_regime([float(b["close"]) for b in bars]);risk=macro["financial_regime"]
            intra=db.table("intraday_prices").select("bar_start,close").eq("asset",asset).order("bar_start",desc=True).limit(16).execute().data
            tf=timeframe_factors(bars,intra,now)
            def change(code,band):
                item=indicators.get(code) or {}
                return -sign(float(item["change"]),band) if item.get("state")=="recent" and item.get("change") is not None else None
            dollar=(base.get("contributing_factors") or {}).get("dxy_trend")
            breadth=macro["liquidity_breadth"]
            f={**tf,"real_yields":change("DFII10",.1),"dollar":{"up":-1,"down":1,"flat":0}.get(dollar),
               "liquidity":sign(breadth["expanding"]-breadth["contracting"],0) if breadth["covered"]>=2 else None,
               "financial_conditions":{"risk_on":1,"risk_off":-1,"mixed":0}.get(risk),
               "credit":change("BAMLH0A0HYM2",.15),"volatility":change("VIXCLS",2)}
            # Weight only observed price features in the directional challenger.
            # Macro data remains descriptive, never a directional vote.
            price_inputs={**tf,**(primary_detail.get("price_factors") or {})}
            w={"structure":30,"liquidity":20,"timeframes":15,"intermarket":15,"learning":10,"intraday":5}
            if regime.startswith("trending"):w["structure"]*=1.25;w["timeframes"]*=1.25
            if regime=="volatile":w["intraday"]*=.5
            macro_score=weighted(price_inputs,w)
            momentum=weighted(tf,{"daily":3,"weekly":2,"monthly":1,"intraday":1})
            if tf["daily"] is None:macro_score["decision"]=momentum["decision"]="neutral"
            c=await calibrated.get_calibrated(asset)
            if not c or c["observation_date"]!=obs or c["run_date"]!=today:raise ValueError("Missing calibrated model")
            eligible=c["metrics"]["calibration_eligible"]
            probability=float(c["probability"])
            cs={"score":round(2*probability-1,4),"coverage":1,"decision":c["forecast"]}
            d=drift(existing[ENSEMBLE])
            votes={"macro":macro_score["decision"] if macro_score["coverage"]>=.65 else None,"momentum":momentum["decision"] if momentum["coverage"]>=.65 else None,"calibrated":c["forecast"] if eligible else None}
            for v,key in [(REGIME,"macro"),(MOMENTUM,"momentum"),(CALIBRATED,"calibrated")]:
                if drift(existing[v])["status"]=="deteriorating":votes[key]=None
            ensemble=price_consensus(primary,votes["momentum"],votes["calibrated"],regime,d["status"])
            for candidate in (macro_score,momentum,cs):candidate["decision"]=price_gate(candidate["decision"],primary)
            votes["primary"]=primary
            votes["macro"]=None
            factors={"price_regime":regime,"financial_regime":risk,"inflation_regime":macro["inflation_regime"],"input_values":price_inputs,"macro_context_only":f,"macro_observed_at":macro["checked_at"]}
            records=[(REGIME,macro_score,{**factors,"weights":macro_score["weights"],"contributions":macro_score["contributions"]}),
                     (MOMENTUM,momentum,{**factors,"weights":momentum["weights"],"contributions":momentum["contributions"]}),
                     (CALIBRATED,cs,{**factors,"probability_up":probability,"calibration_eligible":eligible,"brier":c["metrics"]["brier"]}),
                     (ENSEMBLE,ensemble,{**factors,"votes":votes,"guard":ensemble["guard"],"drift":d})]
            for version,result,detail in records:
                row={"asset":asset,"model_version":version,"observation_date":obs,"generated_at":now.isoformat(),"baseline_decision":base["decision"],
                     "score":result["score"],"coverage":result["coverage"],"decision":result["decision"],"factors":detail}
                saved=db.table("research_forecasts").upsert(row,on_conflict="asset,model_version,observation_date",ignore_duplicates=True).execute()
                stored+=len(saved.data or [])
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"stored":stored,"evaluated":evaluated,"asset_errors":errors}

@ttl_cache(seconds=180)
async def get_competition(asset):
    db=get_supabase();rows={v:load_rows(db,asset,v) for v in MODELS}
    reports=[{"model_version":v,"latest":rows[v][-1] if rows[v] else None,"evidence":evidence.evidence(rows[v]),"drift":drift(rows[v])} for v in MODELS]
    return {"asset":asset,"champion":"price-action-first-v1","promotion":"manual_review_only","models":reports,"comparison":compare_models(rows),
            "calibrated_model":await calibrated.get_calibrated(asset),
            "methodology":"Versioned price-first challengers share the current price-action policy baseline. Macro and news are context only; no model may reverse a confirmed primary direction. Drift and conflicting price signals can cause abstention. Legacy model records remain graded separately."}
