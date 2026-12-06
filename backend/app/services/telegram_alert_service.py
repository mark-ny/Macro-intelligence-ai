"""Price-first, research-only alerts. No orders, no LLM-generated prices.
Persistent claims favor avoiding duplicate sends over retrying ambiguous
delivery. Credentials and Telegram request URLs must never enter logs.
"""
from datetime import datetime,timezone,timedelta
from math import isfinite
import re
import logging
import httpx
from app.config import get_settings
from app.database import get_supabase
from app.services.research_desk_service import get_desk
from app.services.ai_decision_service import get_latest_decision
from app.services.market_data_service import ASSET_SYMBOLS,get_stored_bars
from app.services.advanced_ict_service import utc_time

# HTTPX logs request URLs at INFO, and Telegram embeds the token in the path.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
MIN_RR=1.5
MAX_QUOTE_AGE=timedelta(minutes=45)
LABELS={"XAUUSD":"Gold (XAU/USD spot)","NQ":"Nasdaq proxy (QQQ ETF, not NQ futures)"}

def configuration():
    s=get_settings();token=s.telegram_bot_token.strip();chat=s.telegram_chat_id.strip()
    return s.telegram_alerts_enabled,token,chat

def valid_config(token,chat):
    return bool(re.fullmatch(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,100}",token) and re.fullmatch(r"-?[0-9]{1,20}|@[A-Za-z0-9_]{5,64}",chat))

def opportunity(asset,desk,primary,daily_date,rows,now):
    if not desk or not primary or asset not in LABELS:return None
    report=desk["report"];chief=report["chief_strategist"];bias=report["bias"]
    side={"long":1,"short":-1}.get(bias,0)
    detail=primary.get("contributing_factors") or {}
    if not side or report["setup_grade"] not in ("A","B") or primary.get("decision")!=bias:return None
    if not daily_date or not 0<(now.date()-datetime.fromisoformat(daily_date).date()).days<=4:return None
    if detail.get("model_version")!="price-action-first-v1" or detail.get("observation_date")!=daily_date or desk["observation_date"]!=daily_date:return None
    generated=utc_time(desk["generated_at"])
    if generated>now or generated.date()!=now.date():return None
    if primary["created_at"][:10]!=now.date().isoformat():return None
    # Use only fully closed, validated 15-minute observations after the desk
    # report. Missing or discontinuous session coverage cannot establish a
    # fresh opportunity. Never substitute a stale daily close as entry.
    first=generated.replace(minute=(generated.minute//15)*15,second=0,microsecond=0)
    # Include the report-straddling candle conservatively when checking
    # whether a target or invalidation has already been touched.
    bars=[]
    for row in sorted(rows,key=lambda r:r["bar_start"]):
        t=utc_time(row["bar_start"])
        if t<first or t+timedelta(minutes=15)>now:continue
        if t.minute%15 or t.second or t.microsecond:return None
        o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
        if not all(isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:return None
        bars.append((t,h,l,c))
    if not bars or bars[0][0]!=first or now-(bars[-1][0]+timedelta(minutes=15))>MAX_QUOTE_AGE:return None
    if bars[-1][0]+timedelta(minutes=15)<=generated:return None
    if any(b[0]-a[0]!=timedelta(minutes=15) for a,b in zip(bars,bars[1:])):return None
    stop=float(chief["invalidation"]) if chief["invalidation"] is not None else 0
    entry=round(bars[-1][3],2);stop=round(stop,2)
    if not isfinite(stop) or stop<=0 or side*(entry-stop)<=0:return None
    if any(l<=stop if side==1 else h>=stop for _,h,l,_ in bars):return None
    risk=abs(entry-stop)
    raw_targets=sorted({round(float(t["level"]),2) for t in chief["targets"] if isfinite(float(t["level"])) and float(t["level"])>0},reverse=side==-1)
    if not raw_targets:return None
    # Do not chase a report whose original nearest liquidity objective was
    # already reached; reject the setup instead of choosing a farther TP.
    nearest=raw_targets[0]
    if side*(nearest-entry)<=0 or any(h>=nearest if side==1 else l<=nearest for _,h,l,_ in bars):return None
    if side*(nearest-entry)/risk<MIN_RR:return None
    # Maximum adverse entry preserving the minimum nominal R:R.
    # Conservative two-decimal rounding; the boundary is not a forecast.
    from math import floor,ceil
    boundary=(nearest+MIN_RR*stop)/(1+MIN_RR)
    boundary=(floor(boundary*100) if side==1 else ceil(boundary*100))/100
    if side*(boundary-entry)<0:return None
    targets=[{"price":p,"rr":round(side*(p-entry)/risk,2)} for p in raw_targets if side*(p-entry)>0][:3]
    return {"asset":asset,"instrument":LABELS[asset],"direction":bias,"entry":entry,"entry_limit":boundary,"stop":stop,"targets":targets,
            "grade":report["setup_grade"],"score":report["setup_score"],"observation_date":daily_date,
            "quote_at":(bars[-1][0]+timedelta(minutes=15)).isoformat(),"expires_at":(bars[-1][0]+timedelta(minutes=15)+MAX_QUOTE_AGE).isoformat(),
            "support":chief["support"],"model_status":chief["model_status"]}

def message(signal):
    targets="\n".join(f"• TP{i}: {t['price']:.2f} ({t['rr']:.2f}R)" for i,t in enumerate(signal["targets"],1))
    limit="Maximum long entry" if signal["direction"]=="long" else "Minimum short entry"
    confirmation_note="• Completed 5m directional confirmation observed.\n" if signal.get("confirmation") else ""
    return (f"MACRO INTELLIGENCE AI\nPrice-action research alert\n────────────────────\n\n"
            f"{signal['instrument']} | {signal['direction'].upper()}\n\n"
            "KEY LEVELS\n"
            f"• Entry reference: {signal['entry']:.2f}\n• SL / invalidation: {signal['stop']:.2f}\n{targets}\n"
            f"• {limit}: {signal['entry_limit']:.2f} (nominal 1.5R minimum to TP1)\n\n"
            "EVIDENCE\n"
            f"• Setup grade: {signal['grade']} ({signal['score']}/100 heuristic)\n"
            f"• {', '.join(signal['support'])}\n• Model evidence: {signal['model_status']}\n"
            f"{confirmation_note}\n"
            "TIMING & RISK\n"
            f"• Observed quote: {signal['quote_at']}\n• Review before: {signal['expires_at']}\n\n"
            "Conditional research alert, not a live order. Verify current price, spread, instrument and risk. "
            "Cancel the idea if SL or TP1 has already been reached. No guaranteed return.\n"
            "https://macro-intelligence-ai.vercel.app/research-desk")

async def telegram_send(token,chat,body,markup=None):
    # Do not raise upstream exceptions carrying the credential-bearing URL.
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12,connect=5),follow_redirects=False) as client:
            response=await client.post("https://api.telegram.org/bot"+token+"/sendMessage",
                json={"chat_id":chat,"text":body,"link_preview_options":{"is_disabled":True},**({"reply_markup":markup} if markup else {})})
        if response.status_code>=500:return "unknown","ProviderServerError",None
        data=response.json()
        if response.status_code!=200 or data.get("ok") is not True:return "failed","HTTPStatus"+str(response.status_code),None
        mid=data.get("result",{}).get("message_id")
        if not isinstance(mid,int):return "unknown","InvalidProviderResponse",None
        return "sent",None,mid
    except Exception:return "unknown","DeliveryUncertain",None

async def deliver(key,asset,payload,body,token,chat,markup=None):
    db=get_supabase()
    claim=db.table("telegram_alert_deliveries").upsert({"alert_key":key,"asset":asset,"payload":payload,"status":"sending"},on_conflict="alert_key",ignore_duplicates=True).execute()
    if not claim.data:
        existing=db.table("telegram_alert_deliveries").select("status,error_code").eq("alert_key",key).limit(1).execute().data
        if existing and existing[0]["status"]!="sent":return "previous_attempt",existing[0].get("error_code") or "DeliveryNotConfirmed"
        return "duplicate",None
    status,error,mid=await telegram_send(token,chat,body,markup) if markup else await telegram_send(token,chat,body)
    saved=db.table("telegram_alert_deliveries").update({"status":status,"error_code":error,"message_id":mid,"finished_at":datetime.now(timezone.utc).isoformat()}).eq("alert_key",key).eq("status","sending").execute()
    if not saved.data:return "unknown","DeliveryRecordNotUpdated"
    return status,error

async def refresh_alerts(asset_filter=None,require_5m=False):
    enabled,token,chat=configuration()
    if not enabled:return {"state":"disabled","sent":0,"asset_errors":{}}
    if not valid_config(token,chat):return {"state":"configuration_required","sent":0,"asset_errors":{"telegram":"InvalidConfiguration"}}
    db=get_supabase();now=datetime.now(timezone.utc);sent=0;skipped={};errors={}
    for asset in (ASSET_SYMBOLS if asset_filter is None else asset_filter):
        try:
            # The proxy Q/ICT evidence is not evidence for this price-first
            # alert policy. Never use a different model or instrument to
            # certify Nasdaq alerts. Keep research and lifecycle tracking.
            if asset=="NQ":
                skipped[asset]="outbound_withheld_exact_policy_validation_required";continue
            desk=(await get_desk(asset))["latest"]
            primary=await get_latest_decision(asset)
            daily=await get_stored_bars(asset,days_back=14)
            dates=[b["datetime"][:10] for b in daily if b["datetime"][:10]<now.date().isoformat()]
            rows=db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(96).execute().data
            signal=opportunity(asset,desk,primary,max(dates) if dates else None,rows,now)
            if not signal:skipped[asset]="no_qualified_fresh_setup";continue
            if require_5m:
                from app.services.fast_scan_service import confirmation
                five=db.table("entry_confirmation_bars").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(3).execute().data
                if not confirmation(five,signal,now):skipped[asset]="no_five_minute_confirmation";continue
                signal["confirmation"]="completed_5m_directional_break"
            key="setup:v1:"+asset+":"+signal["observation_date"]
            from app.services.signal_lifecycle_service import destination_hash,register_signal
            payload={**signal,"destination_hash":destination_hash(token,chat)}
            status,error=await deliver(key,asset,payload,message(signal),token,chat)
            if status in ("sent","duplicate"):await register_signal(key,signal,token,chat)
            if status=="sent":sent+=1
            elif status=="duplicate":skipped[asset]="already_claimed"
            else:errors[asset]=error or "DeliveryFailed"
        except Exception as exc:errors[asset]=type(exc).__name__
    return {"state":"enabled","sent":sent,"skipped":skipped,"asset_errors":errors}

async def admin_status():
    enabled,token,chat=configuration()
    rows=get_supabase().table("telegram_alert_deliveries").select("asset,status,created_at,finished_at,error_code,payload").order("created_at",desc=True).limit(20).execute().data
    for row in rows:
        row["payload"].pop("destination_hash",None)
    return {"enabled":enabled,"token_configured":bool(token),"chat_configured":bool(chat),"valid_configuration":valid_config(token,chat),"recent":rows}

async def test_delivery():
    _,token,chat=configuration()
    if not valid_config(token,chat):return {"status":"configuration_required"}
    hour=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    status,error=await deliver("test:"+hour,"TEST",{"kind":"test"},"Macro Intelligence AI: Telegram connection test. No trade signal.",token,chat)
    return {"status":status,"error_code":error}
