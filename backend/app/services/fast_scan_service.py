"""Optional quota-bounded supplemental scans, sharing workflow concurrency.
One claim per asset, resolution and UTC quarter-hour. At most 120 extra
requests per UTC day by the session/slot policy (not an account-wide cap).
5m confirmation is optional; no LLM calls or extra paid subscriptions.
"""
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

async def fetch_claim(asset,resolution,now,client):
    db=get_supabase();slot=scan_slot(now).isoformat();day=now.replace(hour=0,minute=0,second=0,microsecond=0).isoformat()
    count=db.table("fast_scan_claims").select("slot",count="exact").gte("slot",day).limit(1).execute().count or 0
    if count>=DAILY_LIMIT:return "budget_exhausted"
    claim=db.table("fast_scan_claims").upsert({"slot":slot,"asset":asset,"resolution":resolution},on_conflict="slot,asset,resolution",ignore_duplicates=True).execute()
    if not claim.data:return "already_claimed"
    status="failed";diagnostic=None
    try:
        r=await client.get(TIME_SERIES_URL,params={"symbol":ASSET_SYMBOLS[asset],"interval":resolution,"timezone":"UTC","outputsize":96},
            headers={"Authorization":"apikey "+get_settings().twelvedata_api_key})
        r.raise_for_status();p=r.json()
        if p.get("status")=="error":raise ValueError("Provider rejected")
        bars=normalize(p.get("values"),15 if resolution=="15min" else 5,now)
        table="intraday_prices" if resolution=="15min" else "entry_confirmation_bars"
        db.table(table).upsert([{"asset":asset,**b} for b in bars],on_conflict="asset,bar_start").execute()
        if resolution=="5min":db.table(table).delete().eq("asset",asset).lt("bar_start",(now-timedelta(days=7)).isoformat()).execute()
        status="ok"
    except httpx.HTTPStatusError as exc:diagnostic="HTTPStatus"+str(exc.response.status_code)
    except Exception as exc:diagnostic=type(exc).__name__
    db.table("fast_scan_claims").update({"status":status,"diagnostic":diagnostic}).eq("slot",slot).eq("asset",asset).eq("resolution",resolution).execute()
    return status if status=="ok" else diagnostic or "ProviderFailure"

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
            result=await fetch_claim(asset,"15min",now,client);results[asset]=result
            if result=="ok":
                ready.append(asset)
                if s.fast_scan_5m_enabled:
                    five=await fetch_claim(asset,"5min",now,client);results[asset+"_5m"]=five
                    if five not in ("ok","already_claimed","budget_exhausted"):errors[asset+"_5m"]=five
            elif result not in ("already_claimed","budget_exhausted"):errors[asset]=result
    clear_cache()
    alerts=await refresh_alerts(asset_filter=ready,require_5m=s.fast_scan_5m_enabled) if ready else {}
    lifecycle=await refresh_lifecycles() if ready else {}
    return {"state":"scanned","results":results,"asset_errors":errors,"alerts":alerts,"lifecycle":lifecycle}

async def status():
    now=datetime.now(timezone.utc);day=now.replace(hour=0,minute=0,second=0,microsecond=0).isoformat()
    db=get_supabase();rows=db.table("fast_scan_claims").select("slot,asset,resolution,status,diagnostic").gte("slot",day).order("slot",desc=True).limit(120).execute().data
    s=get_settings()
    return {"enabled":s.fast_scan_enabled,"five_minute_enabled":s.fast_scan_5m_enabled,"claims_today":len(rows),"supplemental_limit":DAILY_LIMIT,"recent":rows[:12],"methodology":"Supplemental :15/:30/:45 weekday session scans, best-effort GitHub scheduling, no guarantee of real-time delivery."}
