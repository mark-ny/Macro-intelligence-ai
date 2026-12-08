"""Conservative forward evidence, no automatic model promotion."""
from math import sqrt
from statistics import mean,stdev
from app.cache import ttl_cache
from app.database import get_supabase
from app.services.research_forecast_service import MODEL
from datetime import datetime,timezone
from app.cache import clear_cache
from app.services import adaptive_model_service as supervised, rl_research_service as rl
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.history_service import grade_decision

from app.services.calibrated_model_service import SHADOW_MODEL

DIAGNOSTIC_MODELS={supervised.MODEL:"supervised-fixed-horizon-v1",rl.MODEL:"rl-flat-fixed-horizon-v1",SHADOW_MODEL:"calibration-shrinkage-forward-v1"}

MIN_WINDOWS=60
FEE_PCT=0.10

def evidence(rows):
    # Keep only forecasts generated no earlier than the previous selected
    # exit and with distinct, non-overlapping subsequent entry/exit dates.
    valid=sorted((r for r in rows if r.get("entry_date") and r.get("exit_date") and r.get("evaluated_at") and r.get("pnl_pct") is not None and r.get("baseline_pnl_pct") is not None),key=lambda r:(r["generated_at"],r["id"]))
    selected=[];last_exit=None
    for r in valid:
        if last_exit and (r["generated_at"][:10]<last_exit or r["entry_date"]<=last_exit):continue
        selected.append(r);last_exit=r["exit_date"]
    candidate=[float(r["pnl_pct"])-(FEE_PCT if r["decision"]!="neutral" else 0) for r in selected]
    baseline=[float(r["baseline_pnl_pct"])-(FEE_PCT if r["baseline_decision"]!="neutral" else 0) for r in selected]
    delta=[a-b for a,b in zip(candidate,baseline)]
    n=len(delta)
    # Descriptive uncertainty only: windows can remain serially dependent.
    lower=mean(delta)-2*stdev(delta)/sqrt(n) if n>1 else None
    status="collecting_evidence" if n<MIN_WINDOWS else "review_required" if lower is not None and lower>0 and mean(candidate)>0 else "no_demonstrated_edge"
    return {"recorded":len(rows),"matured":len(valid),"non_overlapping":n,"minimum_windows":MIN_WINDOWS,
            "candidate_mean_net_pct":round(mean(candidate),4) if n else None,"baseline_mean_net_pct":round(mean(baseline),4) if n else None,
            "mean_paired_difference_pct":round(mean(delta),4) if n else None,"descriptive_lower_bound_pct":round(lower,4) if lower is not None else None,
            "status":status,"automatic_promotion":False,"cost_pct":FEE_PCT,
            "methodology":"Prospective paired forecasts only, chronological non-overlap, 10 bps per directional forecast. Descriptive lower bound is not proof of statistical significance; independent review is always required."}

@ttl_cache(seconds=120)
async def get_evidence(asset,model_version=MODEL):
    db=get_supabase()
    q=db.table("research_forecasts").select("id,generated_at,decision,baseline_decision,pnl_pct,baseline_pnl_pct,entry_date,exit_date,evaluated_at").eq("asset",asset).eq("model_version",model_version).order("generated_at").order("id")
    rows=[];offset=0
    while True:
        batch=q.range(offset,offset+499).execute().data
        rows.extend(batch)
        if len(batch)<500:break
        offset+=500
    return {"asset":asset,"model_version":model_version,**evidence(rows)}


async def refresh_model_diagnostics():
    """Prospective five-session diagnostics for frozen trained model outputs.

    The RL from-flat target is a fixed-horizon diagnostic, NOT a forward
    test of the sequential trading policy. Never compare it as if it were.
    """
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat()
    stored=evaluated=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            bars=sorted((b for b in await get_stored_bars(asset) if b["datetime"][:10]<today),key=lambda b:b["datetime"])
            if len(bars)<21:raise ValueError("Missing diagnostic bars")
            for source,version in DIAGNOSTIC_MODELS.items():
                runs=db.table("adaptive_model_runs").select("id,forecast,run_date,observation_date").eq("asset",asset).eq("model_version",source).eq("run_date",today).limit(1).execute().data
                if runs and runs[0]["observation_date"]==bars[-1]["datetime"][:10] and (now.date()-datetime.fromisoformat(bars[-1]["datetime"][:10]).date()).days<=7:
                    run=runs[0];move=float(bars[-1]["close"])/float(bars[-21]["close"])-1
                    baseline="long" if move>0 else "short" if move<0 else "neutral"
                    result=db.table("research_forecasts").upsert({"asset":asset,"model_version":version,"observation_date":run["observation_date"],
                        "generated_at":now.isoformat(),"decision":run["forecast"],"score":{"long":1,"short":-1,"neutral":0}[run["forecast"]],
                        "coverage":1,"factors":{"model_run":run["id"],"source_model":source},"baseline_decision":baseline},
                        on_conflict="asset,model_version,observation_date",ignore_duplicates=True).execute()
                    stored+=len(result.data or [])
                pending=db.table("research_forecasts").select("*").eq("asset",asset).eq("model_version",version).is_("evaluated_at","null").order("generated_at").limit(500).execute().data
                for row in pending:
                    generated=datetime.fromisoformat(row["generated_at"].replace("Z","+00:00"))
                    if bars[0]["datetime"][:10]>generated.date().isoformat():continue
                    a=grade_decision(bars,generated,row["decision"],as_of=now)
                    b=grade_decision(bars,generated,row["baseline_decision"],as_of=now)
                    if a is None or b is None:continue
                    db.table("research_forecasts").update({"outcome":a["outcome"],"pnl_pct":a["pnl_pct"],"baseline_pnl_pct":b["pnl_pct"],
                        "entry_date":a["entry_date"],"exit_date":a["exit_date"],"evaluated_at":now.isoformat()}).eq("id",row["id"]).is_("evaluated_at","null").execute()
                    evaluated+=1
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"stored":stored,"evaluated":evaluated,"asset_errors":errors}
