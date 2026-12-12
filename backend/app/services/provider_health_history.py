"""Scheduled health samples, not continuous uptime or execution evidence.
Separate version namespace in existing server-only cohort ledger.
"""
from datetime import timedelta
from math import isfinite
from statistics import median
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

def observed_tick_spread(quote,now):
    """One verified native quote sample, not a candle spread or execution fill."""
    if not isinstance(quote,dict) or quote.get("fresh") is not True:return None
    try:
        stamp=feed.parse(quote["timestamp"])
        bid=feed.finite(quote["bid"]);ask=feed.finite(quote["ask"])
        seconds=(now-stamp).total_seconds()
        if not 0<=seconds<=20 or not 0<bid<=ask:return None
        bps=(ask-bid)/((ask+bid)/2)*10000
        if not isfinite(bps):return None
        return {"spread_price":round(ask-bid,6),"spread_bps":round(bps,4),
                "quote_at":stamp.isoformat(),"basis":"sampled_native_bid_ask_tick",
                "actual_fill_verified":False}
    except (KeyError,TypeError,ValueError,OverflowError,feed.FeedError):
        return None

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
    prior_hour=samples.get(hour,{})
    item={"state":state,"refresh_failed":bool(result.get("asset_errors")),"observed_at":now.isoformat()}
    if provider=="tickerall":
        try:
            from app.services import tickerall_stream as stream
            tick=observed_tick_spread(stream.snapshot().get("quotes",{}).get(symbol),now)
        except (KeyError,TypeError,ValueError,feed.FeedError):
            tick=None
        if tick:item["tick_spread"]=tick
        elif isinstance(prior_hour.get("tick_spread"),dict):
            # A later HTTP refresh must not erase a real earlier same-hour tick.
            item["tick_spread"]=prior_hour["tick_spread"]
    samples[hour]=item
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
    spread_items=[]
    for day in days:
        for item in day["samples"]:
            tick=item.get("tick_spread")
            if (isinstance(tick,dict) and tick.get("basis")=="sampled_native_bid_ask_tick"
                    and isinstance(tick.get("spread_bps"),(float,int))
                    and isfinite(tick["spread_bps"]) and tick["spread_bps"]>=0):
                spread_items.append(tick)
    spread_bps=[v["spread_bps"] for v in spread_items]
    quote_spreads={"samples":len(spread_bps),
                   "median_bps":round(median(spread_bps),4) if spread_bps else None,
                   "maximum_bps":round(max(spread_bps),4) if spread_bps else None,
                   "latest_quote_at":max((v["quote_at"] for v in spread_items),default=None),
                   "actual_fill_verified":False,
                   "historical_bar_spread_replaced":False,
                   "basis":"Sparse scheduled native tick snapshots; not executable entry/exit costs."}
    return {"state":"sampled_history","provider":provider,"symbol":symbol,"samples":sum(counts.values()),"states":counts,"failed_refresh_samples":failed,"days":days,
            "quote_spread_evidence":quote_spreads,
            "methodology":"One scheduled observation per UTC hour; gaps unobserved, not outages. Native bid/ask snapshots are sparse, not actual fills or historical bar spreads."}
