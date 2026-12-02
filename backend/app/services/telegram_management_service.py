"""Opt-in digest and private destination-only read-only commands."""
from datetime import datetime,timezone,timedelta
from hmac import compare_digest
import re
import httpx
from app.config import get_settings
from app.database import get_supabase
from app.services.telegram_alert_service import configuration,valid_config,deliver
from app.services.signal_lifecycle_service import destination_hash,get_lifecycles
from app.services.ai_decision_service import get_latest_decision

def summary(rows):
    counts={}
    for row in rows:counts[row["status"]]=counts.get(row["status"],0)+1
    return f"Tracked opportunities: {len(rows)}\n"+("\n".join(k.replace("_"," ")+": "+str(v) for k,v in sorted(counts.items())) or "No opportunities recorded.")+"\nObserved levels only; no actual broker fills or realized P&L."

def period_rows(token,chat,start,end):
    return get_supabase().table("signal_lifecycles").select("status,created_at").eq("destination_hash",destination_hash(token,chat)).gte("created_at",start.isoformat()).lt("created_at",end.isoformat()).limit(100).execute().data

async def refresh_reports():
    enabled,token,chat=configuration()
    if not enabled or not get_settings().telegram_reports_enabled:return {"state":"disabled","asset_errors":{}}
    if not valid_config(token,chat):return {"state":"configuration_required","asset_errors":{"telegram":"InvalidConfiguration"}}
    now=datetime.now(timezone.utc);today=now.replace(hour=0,minute=0,second=0,microsecond=0);errors={};sent=0
    periods=[("daily",today-timedelta(days=1),today)]
    if today.weekday()==0:periods.append(("weekly",today-timedelta(days=7),today))
    for kind,start,end in periods:
        key="report:"+kind+":"+end.date().isoformat()+":"+destination_hash(token,chat)[:16]
        try:
            rows=period_rows(token,chat,start,end)
            body=f"MACRO INTELLIGENCE AI | {kind.upper()} OBSERVATION REPORT\nSignals created {start.date()} to {end.date()} (end exclusive, UTC); status at report generation.\n"+summary(rows)
            status,error=await deliver(key,"TEST",{"kind":kind+"_summary","period_end":end.date().isoformat()},body,token,chat)
            if status=="sent":sent+=1
            elif status not in ("duplicate","previous_attempt"):errors[kind]=error or "DeliveryFailed"
        except Exception as exc:errors[kind]=type(exc).__name__
    return {"state":"enabled","sent":sent,"asset_errors":errors}

def webhook_allowed(secret):
    expected=get_settings().telegram_webhook_secret
    return bool(len(expected)>=32 and len(secret)<=256 and re.fullmatch(r"[A-Za-z0-9_-]{32,256}",expected) and compare_digest(expected.encode(),secret.encode()))

def private_destination(chat):
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}",chat))

async def register_webhook():
    _,token,chat=configuration();secret=get_settings().telegram_webhook_secret
    if not valid_config(token,chat) or not private_destination(chat) or not webhook_allowed(secret):
        return {"status":"private_chat_and_secret_required"}
    try:
        async with httpx.AsyncClient(timeout=12,follow_redirects=False) as client:
            response=await client.post("https://api.telegram.org/bot"+token+"/setWebhook",json={
                "url":"https://macro-intelligence-ai-backend.onrender.com/api/telegram/webhook",
                "secret_token":secret,"allowed_updates":["message"],"drop_pending_updates":True,
                "max_connections":1})
        return {"status":"registered" if response.status_code==200 and response.json().get("ok") is True else "registration_failed"}
    except Exception:return {"status":"registration_unconfirmed"}

async def handle_command(update):
    enabled,token,chat=configuration()
    if not enabled or not valid_config(token,chat) or not private_destination(chat):return {"ok":True}
    if not isinstance(update,dict):return {"ok":True}
    msg=update.get("message");uid=update.get("update_id")
    if not isinstance(msg,dict) or type(uid) is not int or not 0<=uid<10**16:return {"ok":True}
    dest=msg.get("chat") or {};sender=msg.get("from") or {}
    if dest.get("type")!="private" or str(dest.get("id"))!=chat or str(sender.get("id"))!=chat:return {"ok":True}
    cmd=msg.get("text")
    if cmd not in ("/signals","/bias","/performance","/status","/help"):return {"ok":True}
    now=datetime.now(timezone.utc)
    key="command:"+destination_hash(token,chat)[:16]+":"+str(uid)
    if cmd=="/signals":
        rows=(await get_lifecycles())["signals"]
        active=[r for r in rows if r["status"] in ("waiting","tracking")][:4]
        body="Tracked opportunities (may be delayed):\n"+("\n".join(r["state"]["signal"]["instrument"]+" "+r["status"]+" | entry "+str(r["state"]["signal"]["entry"])+" | SL "+str(r["state"]["signal"]["stop"])+" | TP "+", ".join(str(t["price"]) for t in r["state"]["signal"]["targets"]) for r in active) or "No active tracked opportunities.")
    elif cmd=="/bias":
        lines=[]
        for asset in ("XAUUSD","NQ"):
            r=await get_latest_decision(asset)
            if r:
                date=(r.get("contributing_factors") or {}).get("observation_date")
                recent=bool(date and 0<(now.date()-datetime.fromisoformat(date).date()).days<=4 and r["created_at"][:10]==now.date().isoformat())
                lines.append(("QQQ proxy" if asset=="NQ" else asset)+": "+(r["decision"] if recent else "stale / unavailable")+" | observed "+str(date))
        body="Price-first daily bias (not a live quote):\n"+("\n".join(lines) or "Unavailable")
    elif cmd=="/performance":
        body="Last seven days of tracked opportunities, not actual performance:\n"+summary(period_rows(token,chat,now-timedelta(days=7),now))
    elif cmd=="/status":body="Opportunity alerts enabled. Hourly research workflow; no live orders. Check the web terminal for data freshness."
    else:body="/signals — tracked opportunities\n/bias — dated price bias\n/performance — observation counts\n/status — alert mode"
    await deliver(key,"TEST",{"kind":"command","command":cmd},body,token,chat)
    return {"ok":True}
