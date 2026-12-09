"""Bounded, read-only learning diagnostics; never promote or place trades."""
from collections import Counter
from statistics import mean
from math import isfinite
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

def strategy_comparison(rows):
    """Matched chronological comparison of independent virtual trades; no promotion."""
    by={}
    for r in rows:
        try:
            risk=float(r["state"]["risk_usd"]); pnl=float(r["net_pnl_usd"])
            if risk<=0 or not isfinite(risk) or not isfinite(pnl):continue
            key=(r["observation_date"],r["asset"])
            by.setdefault(key,{})[r["strategy"]]=(pnl/risk,r["state"]["last_date"])
        except (KeyError,TypeError,ValueError):continue
    baseline="structure_target_v1"; reports=[]
    for candidate in ("scaled_exit_v1","displacement_v1"):
        pairs=sorted((key[0],v[candidate][0]-v[baseline][0],max(v[candidate][1],v[baseline][1])) for key,v in by.items() if baseline in v and candidate in v)
        if len(pairs)<40:
            reports.append({"candidate":candidate,"matched":len(pairs),"state":"collecting_evidence","development_edge_r":None,"holdout_edge_r":None});continue
        cutoff=pairs[len(pairs)//2][0]
        dev=[x[1] for x in pairs if x[2]<cutoff and x[0]<cutoff];hold=[x[1] for x in pairs if x[0]>=cutoff]
        d=round(mean(dev),4) if len(dev)>=20 else None
        h=round(mean(hold),4) if len(hold)>=20 else None
        state="collecting_evidence" if d is None or h is None else "review_required" if d>0 and h>0 else "no_demonstrated_edge"
        reports.append({"candidate":candidate,"matched":len(pairs),"state":state,"development_edge_r":d,"holdout_edge_r":h})
    return reports

def native_freshness():
    from app.services import tickerall_service as gold,marginpad_service as nasdaq
    db=get_supabase();now=datetime.now(timezone.utc);out=[]
    sources=[]
    if gold.configured():
        sources.extend(("tickerall",gold.dataset(),s) for s in gold.symbols())
    if nasdaq.enabled():
        sources.append(("marginpad",nasdaq.dataset(),nasdaq.symbol()))
    for provider,dataset,symbol in sources:
        for frame,threshold in ((("M5",4),("M15",4),("M30",8),("H1",8),("H4",12),("D1",96),("W1",240)) if provider=="tickerall" else (("M15",4),("H1",8),("H4",12))):
            rows=db.table("broker_candles").select("bar_start").eq("dataset",dataset).eq("symbol",symbol).eq("timeframe",frame).order("bar_start",desc=True).limit(1).execute().data
            last=rows[0]["bar_start"] if rows else None
            age=round((now-timestamp(last)).total_seconds()/3600,2) if last else None
            state="missing" if age is None else "age_review" if age>threshold else "recent"
            out.append({"provider":provider,"symbol":symbol,"frame":frame,"last_bar":last,"age_hours":age,"state":state})
    return {"frames":out,"basis":"Age-based review only; does not establish whether the provider market was open."}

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
    strategy_rows=db.table("strategy_lab_positions").select("asset,strategy,observation_date,state,net_pnl_usd").eq("status","closed").order("observation_date",desc=True).limit(500).execute().data
    from app.services.gold_broker_learning import symbol
    from app.services import tickerall_service as feed
    daily=db.table("price_learning_cohorts").select("version,observation_date,frozen_at,historical,forward").eq("asset","XAUUSD").eq("version","gold-risk-double-q-v1").order("frozen_at",desc=True).limit(1).execute().data
    native=db.table("broker_learning_cohorts").select("version,observation_date,frozen_at,historical,forward").eq("dataset",feed.dataset()).eq("symbol",symbol()).eq("version","native-gold-session-specialists-v2").order("frozen_at",desc=True).limit(1).execute().data if feed.configured() and symbol() else []
    def entry_row(version):
        return db.table("broker_learning_cohorts").select("version,observation_date,frozen_at,historical,forward").eq("dataset",feed.dataset()).eq("symbol",symbol()).eq("version",version).order("frozen_at",desc=True).limit(1).execute().data if feed.configured() and symbol() else []
    entry=entry_row("native-gold-adaptive-entry-v1");progress=entry_row("native-gold-adaptive-progress-v1")
    pooled=db.table("price_learning_cohorts").select("version,observation_date,frozen_at,historical,forward").eq("asset","XAUUSD").eq("version","gold-risk-double-q-pooled-v2").order("frozen_at",desc=True).limit(1).execute().data
    gold_review={"pooled":pooled[0] if pooled else None,"entry":entry[0] if entry else None,"progress":progress[0] if progress else None,"daily":daily[0] if daily else None,"native":native[0] if native else None,"production_policy":"unchanged","automatic_promotion":False}
    return {"gold_review":gold_review,"checked_at":now.isoformat(),"assets":assets,"strategy_comparison":strategy_comparison(strategy_rows),"research_only":True,"methodology":"UTC run dates; latest 200 resolved version-2 ICT records per asset, not realized trades. Drift compares two adjacent 30-record windows and is descriptive. Frozen cohorts wait for genuinely new bars."}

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

async def scheduled_check():
    data=await asyncio.to_thread(load)
    now=timestamp(data["checked_at"]);errors={}
    for a in data["assets"]:
        if not a["last_run"] or now-timestamp(a["last_run"])>timedelta(hours=36):
            errors[a["asset"]]="LearningRunOverdue"
    return {"state":"review" if errors else "active","asset_errors":errors}
