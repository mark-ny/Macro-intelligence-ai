"""Historical-only continuity during provider outages. Never route live execution or mix datasets."""
from datetime import timedelta
from math import isfinite
from app.services import tickerall_service as native

def historical_reference(bars,seconds,now):
    if not bars or seconds<=0:return None
    row=bars[-1]
    try:
        start=native.parse(row["datetime"]);close=float(row["close"]);end=start+timedelta(seconds=seconds)
        if end>now or not isfinite(close) or close<=0:return None
        return {"bar_start":start.isoformat(),"completed_at":end.isoformat(),"close":close,"age_seconds":max(0,int((now-end).total_seconds())),"live":False,"executable":False}
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError,native.FeedError):return None

def report(provider,symbol,reference):
    return {"provider":provider,"symbol":symbol,"state":"historical_reference_available" if reference else "no_reference",
            "last_completed_reference":reference,"live_failover":"blocked_no_verified_equivalent_feed",
            "can_substitute_for_live_quote":False,"can_mix_training_datasets":False}

def gold(symbol):
    if not native.configured() or symbol not in native.symbols():return report("tickerall",symbol,None)
    from app.database import get_supabase
    rows=native.filt(get_supabase().table("broker_candles").select("bar_start,close"),symbol,"M15").order("bar_start",desc=True).limit(1).execute().data
    bars=[{"datetime":r["bar_start"],"close":r["close"]} for r in rows]
    return report("tickerall",symbol,historical_reference(bars,900,native.now()))
