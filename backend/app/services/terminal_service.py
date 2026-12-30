"""Read-only price-first terminal; no new market provider requests."""
import logging
from datetime import datetime,timezone
from app.cache import ttl_cache
from app.database import get_supabase
from app.services.market_data_service import get_stored_bars,resample_bars
from app.services.ict_workspace_service import get_workspace,clean_bars
from app.services.research_desk_service import get_desk
from app.services.ai_decision_service import get_latest_decision
from app.services.telegram_alert_service import opportunity
from app.services.continuous_learning_service import get_learning
from app.services.data_status_service import get_data_status
from app.services.intraday_models_service import clean,complete_buckets, model_snapshot

logger = logging.getLogger(__name__)


def read_intraday(asset, minutes, now):
    """Keep unavailable intervals empty. Never patch a series using a different feed."""
    table, limit = ("intraday_prices", 600) if minutes == 15 else ("entry_confirmation_bars", 480)
    try:
        rows = (get_supabase().table(table).select("bar_start,open,high,low,close")
                .eq("asset", asset).order("bar_start", desc=True).limit(limit).execute().data)
        return rows, clean(rows, now, minutes=minutes)
    except Exception as exc:
        logger.warning("Terminal %s %sm unavailable (%s)", asset, minutes, type(exc).__name__)
        return [], []


@ttl_cache(seconds=60)
async def terminal(asset):
    now=datetime.now(timezone.utc)
    workspace=await get_workspace(asset)
    bars=clean_bars(await get_stored_bars(asset,days_back=800),now)
    rows, intra = read_intraday(asset, 15, now)
    _, five = read_intraday(asset, 5, now)
    desk=(await get_desk(asset))["latest"];primary=await get_latest_decision(asset)
    candidate=opportunity(asset,desk,primary,bars[-1]["datetime"] if bars else None,rows,now)
    series={"5m":five,"15m":intra,"1h":complete_buckets(intra,60),"4h":complete_buckets(intra,240),"daily":bars[-500:],"weekly":resample_bars(bars,"1W")[:-1][-120:],"monthly":resample_bars(bars,"1M")[:-1][-90:]}
    try:
        models = model_snapshot(asset, intra[-480:], now)
    except Exception as exc:
        logger.warning("Terminal radar unavailable (%s)", type(exc).__name__)
        models = None
    learning=await get_learning(asset);data=await get_data_status()
    return {"asset":asset,"checked_at":now.isoformat(),"series":series,"workspace":workspace,"candidate":candidate,
            "desk":desk,"intraday_models":models,"learning":{"forward_cohorts":learning["forward_cohorts"],"forward_steps":learning["forward_steps"],"latest":learning["latest"]},
            "data_status":data,"methodology":"Stored completed observations. Weekly/monthly omit current period. Intraday is a delayed stored feed; daily liquidity overlays are not intraday liquidity. Candidate is conditional research, not delivery or execution."}
