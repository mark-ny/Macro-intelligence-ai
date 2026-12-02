"""Read-only price-first terminal; no new market provider requests."""
from datetime import datetime,timezone,timedelta
from app.cache import ttl_cache
from app.database import get_supabase
from app.services.market_data_service import get_stored_bars,resample_bars
from app.services.ict_workspace_service import get_workspace,clean_bars
from app.services.research_desk_service import get_desk
from app.services.ai_decision_service import get_latest_decision
from app.services.advanced_ict_service import utc_time
from app.services.telegram_alert_service import opportunity
from app.services.continuous_learning_service import get_learning
from app.services.data_status_service import get_data_status
from app.services.intraday_models_service import clean,complete_buckets, get_models

@ttl_cache(seconds=60)
async def terminal(asset):
    now=datetime.now(timezone.utc)
    workspace=await get_workspace(asset)
    bars=clean_bars(await get_stored_bars(asset,days_back=800),now)
    rows=get_supabase().table("intraday_prices").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(600).execute().data
    intra=clean(rows,now)
    raw5=get_supabase().table("entry_confirmation_bars").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(480).execute().data
    five=[{"datetime":r["bar_start"],**{k:float(r[k]) for k in ("open","high","low","close")}} for r in reversed(raw5) if utc_time(r["bar_start"])+timedelta(minutes=5)<=now]
    desk=(await get_desk(asset))["latest"];primary=await get_latest_decision(asset)
    candidate=opportunity(asset,desk,primary,bars[-1]["datetime"] if bars else None,rows,now)
    series={"5m":five,"15m":intra,"1h":complete_buckets(intra,60),"4h":complete_buckets(intra,240),"daily":bars[-500:],"weekly":resample_bars(bars,"1W")[:-1][-120:],"monthly":resample_bars(bars,"1M")[:-1][-90:]}
    models=await get_models(asset)
    learning=await get_learning(asset);data=await get_data_status()
    return {"asset":asset,"checked_at":now.isoformat(),"series":series,"workspace":workspace,"candidate":candidate,
            "desk":desk,"intraday_models":models,"learning":{"forward_cohorts":learning["forward_cohorts"],"forward_steps":learning["forward_steps"],"latest":learning["latest"]},
            "data_status":data,"methodology":"Stored completed observations. Weekly/monthly omit current period. Intraday is a delayed stored feed; daily liquidity overlays are not intraday liquidity. Candidate is conditional research, not delivery or execution."}
