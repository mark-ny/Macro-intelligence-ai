"""Operational diagnostics; no credential values or user identities."""
from datetime import datetime,timezone,timedelta
from app.config import get_settings
from app.database import get_supabase
from app.services.data_status_service import get_data_status

async def status():
    db=get_supabase();s=get_settings();now=datetime.now(timezone.utc)
    runs=db.table("refresh_run_reports").select("*").order("reported_at",desc=True).limit(10).execute().data
    used=db.table("openrouter_request_events").select("id",count="exact",head=True).gte("requested_at",(now-timedelta(days=1)).isoformat()).execute().count or 0
    flags={k:bool(getattr(s,k,"")) for k in ("supabase_url","supabase_service_key","fred_api_key","twelvedata_api_key","currents_api_key","openrouter_api_key","refresh_token")}
    return {"checked_at":now.isoformat(),"configured":flags,"openrouter_calls_24h":used,
        "openrouter_limit":min(50,s.openrouter_requests_per_day),"data_status":await get_data_status(),"runs":runs}

def report_run(run_id,attempt,result):
    get_supabase().table("refresh_run_reports").upsert({"run_id":run_id,"attempt":attempt,"result":result,"reported_at":datetime.now(timezone.utc).isoformat()},on_conflict="run_id,attempt").execute()
    return {"recorded":True}
