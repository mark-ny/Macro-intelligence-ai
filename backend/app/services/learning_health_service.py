"""Bounded, read-only learning diagnostics; never promote or place trades."""
from collections import Counter
from datetime import datetime, timezone, timedelta
import asyncio
from app.database import get_supabase
from app.cache import ttl_cache

ASSETS=("XAUUSD","NQ")

def timestamp(value):
    return datetime.fromisoformat(value.replace("Z","+00:00"))

def summarize(rows):
    graded=[r for r in rows if r.get("result") in ("WIN","LOSS")]
    wins=sum(r["result"]=="WIN" for r in graded)
    def rate(group):
        return round(sum(r["result"]=="WIN" for r in group)/len(group),4) if group else None
    recent,prior=graded[:30],graded[30:60]
    drift="insufficient_evidence"
    if len(recent)==len(prior)==30:
        drift="review" if rate(prior)-rate(recent)>=.15 else "no_large_drop_observed"
    failures=Counter(str(r.get("signal_type") or "unknown") for r in graded if r["result"]=="LOSS")
    return {"sample":len(graded),"wins":wins,"losses":len(graded)-wins,"win_rate":rate(graded),
            "recent_rate":rate(recent),"prior_rate":rate(prior),"drift":drift,
            "loss_patterns":dict(failures.most_common(8))}

def cohort_state(row):
    if not row:return "not_started"
    if row.get("forward") is None:return "collecting_forward"
    return str(row["forward"].get("status","evaluated"))

def load():
    db=get_supabase(); now=datetime.now(timezone.utc); since=(now-timedelta(days=6)).date().isoformat()
    assets=[]
    for asset in ASSETS:
        runs=db.table("adaptive_model_runs").select("model_version,run_date,created_at,observation_date,training_samples,validation_samples,metrics").eq("asset",asset).gte("run_date",since).order("created_at",desc=True).limit(100).execute().data
        days=Counter(r["run_date"] for r in runs)
        latest={}
        for r in runs:
            v=r["model_version"]
            if v not in latest:
                m=r.get("metrics") or {}
                latest[v]={"version":v,"run_date":r["run_date"],"observation_date":r["observation_date"],"training_samples":r["training_samples"],"validation_samples":r["validation_samples"],"calibration_eligible":m.get("calibration_eligible"),"brier":m.get("brier"),"base_brier":m.get("base_brier")}
        rows=db.table("reinforcement_learning").select("result,signal_type,generated_at").eq("asset",asset).eq("evaluation_version",2).eq("status","COMPLETE").order("generated_at",desc=True).order("id",desc=True).limit(200).execute().data
        pending=db.table("reinforcement_learning").select("id",count="exact",head=True).eq("asset",asset).eq("evaluation_version",2).eq("status","PENDING").execute().count or 0
        cohorts=db.table("price_learning_cohorts").select("version,observation_date,frozen_at,forward").eq("asset",asset).order("frozen_at",desc=True).limit(30).execute().data
        seen={}
        for r in cohorts:
            if r["version"] not in seen:seen[r["version"]]={"version":r["version"],"frozen_at":r["frozen_at"],"state":cohort_state(r)}
        assets.append({"asset":asset,"last_run":runs[0]["created_at"] if runs else None,"runs_by_day":dict(days),"models":list(latest.values()),"evaluation":{**summarize(rows),"pending":pending},"cohorts":list(seen.values())})
    return {"checked_at":now.isoformat(),"assets":assets,"research_only":True,"methodology":"UTC run dates; latest 200 resolved version-2 ICT records per asset, not realized trades. Drift compares two adjacent 30-record windows and is descriptive. Frozen cohorts wait for genuinely new bars."}

@ttl_cache(seconds=120)
async def report():
    return await asyncio.to_thread(load)

def digest(data):
    lines=["Daily learning health (UTC; research only)"]
    for a in data["assets"]:
        e=a["evaluation"]; rate=e["win_rate"]
        lines.append(a["asset"]+": "+str(sum(a["runs_by_day"].values()))+" runs / 7 days; ICT "+(f"{rate:.1%}" if rate is not None else "unavailable")+f" (n={e['sample']}); drift: {e['drift']}; pending: {e['pending']}")
        failures=[m["version"] for m in a["models"] if m["calibration_eligible"] is False]
        if failures:lines.append("Calibration gate failed: "+", ".join(failures))
    return "\n".join(lines)
