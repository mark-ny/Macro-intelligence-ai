"""Conservative forward evidence, no automatic model promotion."""
from math import sqrt
from statistics import mean,stdev
from app.cache import ttl_cache
from app.database import get_supabase
from app.services.research_forecast_service import MODEL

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
async def get_evidence(asset):
    db=get_supabase()
    q=db.table("research_forecasts").select("id,generated_at,decision,baseline_decision,pnl_pct,baseline_pnl_pct,entry_date,exit_date,evaluated_at").eq("asset",asset).eq("model_version",MODEL).order("generated_at").order("id")
    rows=[];offset=0
    while True:
        batch=q.range(offset,offset+499).execute().data
        rows.extend(batch)
        if len(batch)<500:break
        offset+=500
    return {"asset":asset,"model_version":MODEL,**evidence(rows)}
