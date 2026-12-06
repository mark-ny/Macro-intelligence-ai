"""Scheduled health samples, not continuous uptime or execution evidence.
Separate version namespace in existing server-only cohort ledger.
"""
from datetime import timedelta
from app.services import tickerall_service as feed
from app.database import get_supabase

VERSION="provider-health-hourly-v1"
ALLOWED={"connected","idle","reconnecting","retry_wait","operator_action_required","credential_or_opt_in_required","reviewed_closed","unavailable","market_closed","recent","disabled"}
# One row per UTC day per source, updated only by scheduled refresh. Keep
# 24 sampled hours, no provider responses, account identifiers or credentials.
def scope(provider):
    if provider=="tickerall" and feed.configured():return feed.dataset(),feed.symbols()[0] if feed.symbols() else None
    from app.services import marginpad_service as mp
    if provider=="marginpad" and mp.enabled():return mp.dataset(),mp.symbol()
    return None,None

def query(dataset,symbol):
    return get_supabase().table("broker_learning_cohorts").select("id,observation_date,historical,frozen_at").eq("dataset",dataset).eq("symbol",symbol).eq("version",VERSION)

def sample(provider,result,now):
    dataset,symbol=scope(provider)
    if not dataset or not symbol:return
    recovery=result.get("recovery") or {}
    raw=recovery.get("state") or result.get("state")
    state=raw if raw in ALLOWED else "unavailable" if result.get("asset_errors") else "idle"
    day=now.date().isoformat();hour=str(now.hour)
    rows=query(dataset,symbol).eq("observation_date",day).limit(1).execute().data
    prior=(rows[0].get("historical") or {}).get("samples",{}) if rows else {}
    samples={k:v for k,v in prior.items() if k.isdigit() and 0<=int(k)<24 and isinstance(v,dict)}
    samples[hour]={"state":state,"refresh_failed":bool(result.get("asset_errors")),"observed_at":now.isoformat()}
    get_supabase().table("broker_learning_cohorts").upsert({"dataset":dataset,"symbol":symbol,"version":VERSION,"observation_date":day,"frozen_at":now.isoformat(),"historical":{"samples":samples},"artifact":{"kind":"scheduled_health_only"}},on_conflict="dataset,symbol,version,observation_date").execute()

def report(provider,now):
    dataset,symbol=scope(provider)
    if not dataset or not symbol:return {"state":"disabled","samples":0,"days":[]}
    rows=query(dataset,symbol).gte("observation_date",(now.date()-timedelta(days=29)).isoformat()).order("observation_date",desc=True).limit(30).execute().data
    days=[];counts={};failed=0
    for row in rows:
        valid=[]
        for item in (row.get("historical") or {}).get("samples",{}).values():
            if not isinstance(item,dict) or item.get("state") not in ALLOWED:continue
            valid.append(item);counts[item["state"]]=counts.get(item["state"],0)+1
            failed+=int(item.get("refresh_failed") is True)
        days.append({"date":row["observation_date"],"samples":valid})
    return {"state":"sampled_history","provider":provider,"symbol":symbol,"samples":sum(counts.values()),"states":counts,"failed_refresh_samples":failed,"days":days,"methodology":"One scheduled observation per UTC hour; gaps unobserved, not outages. No continuous uptime estimate."}
