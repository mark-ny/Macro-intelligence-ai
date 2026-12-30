"""Optional quota-bounded supplemental scans, sharing workflow concurrency.
One claim per asset, resolution and UTC quarter-hour. Atomic SQL claims
limit this supplemental scanner to 120 requests per UTC day, not account-wide.
5m confirmation is optional; no LLM calls or extra paid subscriptions.
"""
import asyncio
import logging
from datetime import datetime,timezone,timedelta
from math import isfinite
from zoneinfo import ZoneInfo
import httpx
from app.config import get_settings
from app.database import get_supabase
from app.cache import clear_cache
from app.services.market_data_service import ASSET_SYMBOLS,TIME_SERIES_URL
from app.services.advanced_ict_service import utc_time
from app.services.telegram_alert_service import refresh_alerts
from app.services.signal_lifecycle_service import refresh_lifecycles
NY=ZoneInfo("America/New_York")
DAILY_LIMIT=120
PRICE_ONLY = "price_only"
BAR = timedelta(minutes=15)
logger = logging.getLogger(__name__)

def session_allowed(asset,now):
    ny=now.astimezone(NY);minute=ny.hour*60+ny.minute
    if ny.weekday()>=5:return False
    # US cash-session approximation, not exchange holiday calendar.
    if asset=="NQ":return 9*60+30<=minute<=16*60
    return 2*60<=minute<=16*60

def scan_slot(now):
    return now.replace(minute=now.minute//15*15,second=0,microsecond=0)

def normalize(values,minutes,now):
    out={}
    if not isinstance(values,list):raise ValueError("Missing candles")
    for row in values:
        t=utc_time(row["datetime"])
        if t+timedelta(minutes=minutes)>now:continue
        if t.minute%minutes or t.second or t.microsecond:raise ValueError("Unaligned candle")
        b={"bar_start":t.isoformat(),**{k:float(row[k]) for k in ("open","high","low","close")}}
        if not all(isfinite(b[k]) and b[k]>0 for k in ("open","high","low","close")) or not b["low"]<=min(b["open"],b["close"])<=max(b["open"],b["close"])<=b["high"]:raise ValueError("Invalid OHLC")
        if t in out and b!=out[t]:raise ValueError("Conflicting candles")
        out[t]=b
    if not out:raise ValueError("No completed candles")
    latest=max(out)
    if now-(latest+timedelta(minutes=minutes))>timedelta(minutes=30):raise ValueError("Stale candles")
    return [out[t] for t in sorted(out)]

def confirmation(rows,signal,now):
    # Only consecutive completed 5m candles ending after the candidate's
    # observed 15m close. Directional close through previous two bar range.
    if len(rows)<3:return False
    b=sorted(rows,key=lambda x:utc_time(x["bar_start"]))[-3:]
    times=[utc_time(x["bar_start"]) for x in b]
    if any(y-x!=timedelta(minutes=5) for x,y in zip(times,times[1:])):return False
    end=times[-1]+timedelta(minutes=5)
    if end>now or now-end>timedelta(minutes=15) or end<utc_time(signal["quote_at"]):return False
    side=1 if signal["direction"]=="long" else -1
    close=float(b[-1]["close"]);stop=signal["stop"];target=signal["targets"][0]["price"]
    if side*(close-stop)<=0 or side*(target-close)<=0 or side*(target-close)/abs(close-stop)<1.5:return False
    if side*(close-signal["entry_limit"])>0:return False
    if any(float(x["low"])<=stop or float(x["high"])>=target for x in b) if side==1 else any(float(x["high"])>=stop or float(x["low"])<=target for x in b):return False
    return close>max(float(x["high"]) for x in b[:-1]) if side==1 else close<min(float(x["low"]) for x in b[:-1])

async def fetch_claim(asset,resolution,now,client,*,price_only=False):
    db=get_supabase();slot=scan_slot(now).isoformat()
    claim=await asyncio.to_thread(db.rpc("claim_fast_scan",{"p_slot":slot,"p_asset":asset,"p_resolution":resolution}).execute)
    if claim.data is not True:return "budget_exhausted_or_claimed"
    status="failed";diagnostic=None
    try:
        r=await client.get(TIME_SERIES_URL,params={"symbol":ASSET_SYMBOLS[asset],"interval":resolution,"timezone":"UTC","outputsize":96},
            headers={"Authorization":"apikey "+get_settings().twelvedata_api_key})
        r.raise_for_status();p=r.json()
        if p.get("status")=="error":raise ValueError("Provider rejected")
        bars=normalize(p.get("values"),15 if resolution=="15min" else 5,now)
        table="intraday_prices" if resolution=="15min" else "entry_confirmation_bars"
        await asyncio.to_thread(db.table(table).upsert([{"asset":asset,**b} for b in bars],on_conflict="asset,bar_start").execute)
        if resolution=="5min":await asyncio.to_thread(db.table(table).delete().eq("asset",asset).lt("bar_start",(now-timedelta(days=7)).isoformat()).execute)
        status="ok"
        if price_only:
            diagnostic=PRICE_ONLY
    except httpx.HTTPStatusError as exc:diagnostic="HTTPStatus"+str(exc.response.status_code)
    except Exception as exc:diagnostic=type(exc).__name__
    await asyncio.to_thread(db.table("fast_scan_claims").update({"status":status,"diagnostic":diagnostic}).eq("slot",slot).eq("asset",asset).eq("resolution",resolution).execute)
    return status if status=="ok" else diagnostic or "ProviderFailure"

def take_recovered_scan(asset, now):
    """Allow one delayed workflow to use a successful recovery for its normal checks."""
    return bool(get_supabase().table("fast_scan_claims").update({"diagnostic": None})
                .eq("slot", scan_slot(now).isoformat()).eq("asset", asset)
                .eq("resolution", "15min").eq("status", "ok")
                .eq("diagnostic", PRICE_ONLY).execute().data)


def has_completed_bar(asset, slot, allow_previous):
    latest = slot - BAR
    earliest = latest - BAR if allow_previous else latest
    return bool(get_supabase().table("intraday_prices").select("bar_start")
                .eq("asset", asset).gte("bar_start", earliest.isoformat())
                .lte("bar_start", latest.isoformat()).limit(1).execute().data)


async def recover_prices(now=None):
    """Repair missing completed prices only. Never run alerts, learning or execution."""
    settings = get_settings()
    if not (settings.fast_scan_enabled and settings.twelvedata_api_key):
        return {}
    now = now or datetime.now(timezone.utc)
    slot = scan_slot(now)
    # Give hourly/full and supplemental workflows first chance, including
    # when a sleeping web process is woken by their own refresh requests.
    if now.minute % 15 < (12 if slot.minute == 0 else 6):
        return {}
    assets = [a for a in ASSET_SYMBOLS if session_allowed(a, slot - BAR) and session_allowed(a, slot)]
    if not assets:
        return {}
    # Reserve more of the shared quota for optional confirmations by skipping
    # :00 when the previous quarter was already covered in five-minute mode.
    allow_previous = slot.minute == 0 and settings.fast_scan_5m_enabled
    results = {}
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        for asset in assets:
            try:
                if await asyncio.to_thread(has_completed_bar, asset, slot, allow_previous):
                    continue
                result = await fetch_claim(asset, "15min", now, client, price_only=True)
                if result == "ok":
                    clear_cache()
            except Exception as exc:
                result = type(exc).__name__
            results[asset] = result
            if result not in ("ok", "budget_exhausted_or_claimed"):
                logger.warning("Price recovery for %s failed (%s)", asset, result)
    return results


async def refresh():
    s=get_settings();now=datetime.now(timezone.utc)
    if not s.fast_scan_enabled:return {"state":"disabled","asset_errors":{}}
    # Hourly full workflow owns the :00 slot. Scheduled workflows can be
    # delayed, so use actual UTC time and never claim a duplicate slot.
    if now.minute<15:return {"state":"hourly_slot","asset_errors":{}}
    assets=[a for a in ASSET_SYMBOLS if session_allowed(a,now)]
    if not assets:return {"state":"outside_scan_window","asset_errors":{}}
    results={};ready=[];errors={}
    async with httpx.AsyncClient(timeout=20,follow_redirects=False) as client:
        for asset in assets:
            result=await fetch_claim(asset,"15min",now,client)
            if result=="budget_exhausted_or_claimed" and await asyncio.to_thread(take_recovered_scan,asset,now):
                result="recovered"
            results[asset]=result
            if result in ("ok","recovered"):
                ready.append(asset)
                if s.fast_scan_5m_enabled:
                    five=await fetch_claim(asset,"5min",now,client);results[asset+"_5m"]=five
                    if five not in ("ok","budget_exhausted_or_claimed"):errors[asset+"_5m"]=five
            elif result not in ("budget_exhausted_or_claimed",):errors[asset]=result
    clear_cache()
    alerts=await refresh_alerts(asset_filter=ready,require_5m=s.fast_scan_5m_enabled) if ready else {}
    lifecycle=await refresh_lifecycles() if ready else {}
    return {"state":"scanned","results":results,"asset_errors":errors,"alerts":alerts,"lifecycle":lifecycle}

async def status():
    now=datetime.now(timezone.utc);day=now.replace(hour=0,minute=0,second=0,microsecond=0).isoformat()
    db=get_supabase();rows=db.table("fast_scan_claims").select("slot,asset,resolution,status,diagnostic").gte("slot",day).order("slot",desc=True).limit(120).execute().data
    s=get_settings()
    return {"enabled":s.fast_scan_enabled,"five_minute_enabled":s.fast_scan_5m_enabled,"claims_today":len(rows),"supplemental_limit":DAILY_LIMIT,"recent":rows[:12],"methodology":"Weekday session scans with price-only recovery at :12/:21/:36/:51 UTC while the backend is awake. Shares the supplemental budget. No guarantee of real-time delivery."}
