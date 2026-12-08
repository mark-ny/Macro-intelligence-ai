"""Operational diagnostics; no credential values or user identities."""
from datetime import datetime,timezone,timedelta
from app.config import get_settings
from app.database import get_supabase
from app.services.data_status_service import get_data_status
from app.cache import cache_stats
import sys
try:
    import resource
except ImportError:
    resource=None

async def status():
    db=get_supabase();s=get_settings();now=datetime.now(timezone.utc)
    runs=db.table("refresh_run_reports").select("*").order("reported_at",desc=True).limit(10).execute().data
    used=db.table("openrouter_request_events").select("id",count="exact",head=True).gte("requested_at",(now-timedelta(days=1)).isoformat()).execute().count or 0
    flags={k:bool(getattr(s,k,"")) for k in ("supabase_url","supabase_service_key","fred_api_key","twelvedata_api_key","currents_api_key","openrouter_api_key","refresh_token")}
    usage=resource.getrusage(resource.RUSAGE_SELF) if resource else None
    peak=usage.ru_maxrss/(1024*1024 if sys.platform=="darwin" else 1024) if usage else None
    from app.services.learning_health_service import native_freshness
    import asyncio
    try:native=await asyncio.to_thread(native_freshness)
    except Exception:native={"frames":[],"basis":"Unavailable"}
    return {"learning_feed_freshness":native,"resources":{"peak_rss_mib":round(peak,2) if peak is not None else None,"cpu_user_seconds":round(usage.ru_utime,2) if usage else None,"cpu_system_seconds":round(usage.ru_stime,2) if usage else None,"cache":cache_stats(),"scope":"current process cumulative; peak RSS is not current memory"},"checked_at":now.isoformat(),"configured":flags,"openrouter_calls_24h":used,
        "openrouter_limit":min(50,s.openrouter_requests_per_day),"data_status":await get_data_status(),"runs":runs}

def report_run(run_id,attempt,result):
    get_supabase().table("refresh_run_reports").upsert({"run_id":run_id,"attempt":attempt,"result":result,"reported_at":datetime.now(timezone.utc).isoformat()},on_conflict="run_id,attempt").execute()
    return {"recorded":True}
