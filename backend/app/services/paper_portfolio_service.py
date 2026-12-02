"""Shared research-only simulated portfolio, no broker integration."""
from datetime import datetime,timezone
from app.database import get_supabase
from app.cache import clear_cache,ttl_cache
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.research_forecast_service import MODEL
from app.services.adaptive_model_service import HORIZON,FEE_PCT

STARTING_CASH=10000
NOTIONAL=500

def evaluate_position(position,bars,now):
    generated=position["generated_at"][:10]
    future=sorted((b for b in bars if generated<b["datetime"][:10]<now.date().isoformat()),key=lambda b:b["datetime"])
    if not future:return None
    entry=future[0];price=float(entry["close"])
    # Freeze entry when already open, so a data revision cannot move a fill.
    if position["status"]=="open":
        matches=[i for i,b in enumerate(future) if b["datetime"][:10]==position["entry_date"]]
        if not matches:return None
        future=future[matches[0]:];entry=future[0];price=float(position["entry_price"])
    if price<=0:return None
    result={"status":"open","entry_date":entry["datetime"][:10],"entry_price":price}
    if len(future)<=HORIZON:return result
    exit=future[HORIZON];exit_price=float(exit["close"])
    if exit_price<=0:return result
    side=1 if position["direction"]=="long" else -1
    net=(side*(exit_price/price-1)-FEE_PCT/100)*float(position["notional_usd"])
    return {**result,"status":"closed","exit_date":exit["datetime"][:10],"exit_price":exit_price,"net_pnl_usd":round(net,2),"closed_at":now.isoformat()}

async def refresh_portfolio():
    db=get_supabase();now=datetime.now(timezone.utc);today=now.date().isoformat();opened=closed=0;errors={}
    for asset in ASSET_SYMBOLS:
        try:
            bars=await get_stored_bars(asset)
            active=db.table("paper_positions").select("*").eq("asset",asset).in_("status",["pending","open"]).limit(1).execute().data
            if active:
                update=evaluate_position(active[0],bars,now)
                if update:
                    db.table("paper_positions").update(update).eq("id",active[0]["id"]).eq("status",active[0]["status"]).execute()
                    if update["status"]=="closed":closed+=1
                if not update or update["status"]!="closed":continue
            forecast=db.table("research_forecasts").select("id,generated_at,decision,coverage").eq("asset",asset).eq("model_version",MODEL).order("generated_at",desc=True).limit(1).execute().data
            if not forecast:continue
            f=forecast[0]
            if f["generated_at"][:10]!=today or f["decision"]=="neutral" or float(f["coverage"])<0.65:continue
            pnl=0;offset=0
            query=db.table("paper_positions").select("net_pnl_usd").eq("status","closed").order("id")
            while True:
                batch=query.range(offset,offset+499).execute().data
                pnl+=sum(float(p["net_pnl_usd"]) for p in batch)
                if len(batch)<500:break
                offset+=500
            if STARTING_CASH+pnl<2*NOTIONAL:continue
            response=db.table("paper_positions").upsert({"forecast_id":f["id"],"asset":asset,"direction":f["decision"],"generated_at":f["generated_at"],"notional_usd":NOTIONAL},on_conflict="forecast_id",ignore_duplicates=True).execute()
            opened+=len(response.data or [])
        except Exception as exc:errors[asset]=type(exc).__name__
    clear_cache()
    return {"positions_created":opened,"positions_closed":closed,"asset_errors":errors}

@ttl_cache(seconds=120)
async def get_portfolio():
    db=get_supabase();rows=[];offset=0
    query=db.table("paper_positions").select("*").order("generated_at",desc=True).order("id")
    while True:
        batch=query.range(offset,offset+499).execute().data
        rows.extend(batch)
        if len(batch)<500:break
        offset+=500
    realized=sum(float(r["net_pnl_usd"]) for r in rows if r["status"]=="closed")
    exposure=sum(float(r["notional_usd"]) for r in rows if r["status"]!="closed")
    return {"starting_cash":STARTING_CASH,"realized_pnl":round(realized,2),"realized_equity":round(STARTING_CASH+realized,2),"reserved_notional":exposure,"positions":rows[:30],
        "closed_count":sum(r["status"]=="closed" for r in rows),"methodology":"Shared simulated portfolio; new entries follow the versioned price-first policy, existing positions finish their original horizon. Fixed $500 notional per asset, one active position per asset, next completed close, five-session exit, 10 bps round-trip cost. No live execution, leverage, intraday stop fills or unrealized mark-to-market."}
