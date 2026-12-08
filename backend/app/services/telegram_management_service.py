"""Opt-in digest and private destination-only read-only commands."""
from datetime import datetime,timezone,timedelta
from hmac import compare_digest
import re
import asyncio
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
            body=f"MACRO INTELLIGENCE AI\n{kind.title()} observation report\n────────────────────\n\nSignals created {start.date()} to {end.date()} (end exclusive, UTC); status at report generation.\n"+summary(rows)
            if kind=="daily":
                try:
                    from app.services.learning_health_service import report,digest
                    body+="\n\n"+digest(await report())
                    from app.services.learning_health_service import native_freshness
                    health=await asyncio.to_thread(native_freshness)
                    flagged=[x["provider"]+" "+x["symbol"]+" "+x["frame"] for x in health["frames"] if x["state"]!="recent"]
                    if flagged:body+="\nFeed age review (session status not verified): "+", ".join(flagged)
                except Exception:body+="\n\nLearning health unavailable; check dashboard."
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
                "secret_token":secret,"allowed_updates":["message","callback_query"],"drop_pending_updates":False,
                "max_connections":1})
        return {"status":"registered" if response.status_code==200 and response.json().get("ok") is True else "registration_failed"}
    except Exception:return {"status":"registration_unconfirmed"}

async def handle_command(update,background=None):
    enabled,token,chat=configuration()
    if not enabled or not valid_config(token,chat) or not private_destination(chat):return {"ok":True}
    if not isinstance(update,dict):return {"ok":True}
    msg=update.get("message");uid=update.get("update_id")
    callback=update.get("callback_query")
    if isinstance(callback,dict):
        source=callback.get("message") or {};sender=callback.get("from") or {}
        if not isinstance(source,dict):return {"ok":True}
        dest=source.get("chat") or {}
        command=callback.get("data");cid=callback.get("id")
        allowed={"/gold","/nasdaq","/learning","/calendar","/sessions","/alerts","/settings","/setups","/review","/journal","/agents","/menu"}
        if not isinstance(sender,dict) or not isinstance(dest,dict) or dest.get("type")!="private" or str(dest.get("id"))!=chat or str(sender.get("id"))!=chat or not isinstance(command,str) or command not in allowed or not isinstance(cid,str) or not 1<=len(cid)<=128:return {"ok":True}
        try:
            async with httpx.AsyncClient(timeout=5,follow_redirects=False) as client:
                await client.post("https://api.telegram.org/bot"+token+"/answerCallbackQuery",json={"callback_query_id":cid})
        except Exception:pass
        msg={"chat":dest,"from":sender,"text":command}
    if not isinstance(msg,dict) or type(uid) is not int or not 0<=uid<10**16:return {"ok":True}
    dest=msg.get("chat") or {};sender=msg.get("from") or {}
    if not isinstance(dest,dict) or not isinstance(sender,dict):return {"ok":True}
    if dest.get("type")!="private" or str(dest.get("id"))!=chat or str(sender.get("id"))!=chat:return {"ok":True}
    if isinstance(msg.get("voice"),dict):
        from app.services import telegram_voice
        await telegram_voice.accept(uid,token,chat,msg["voice"],background)
        return {"ok":True}
    cmd=msg.get("text")
    if not isinstance(cmd,str) or not cmd.strip() or len(cmd)>2000:return {"ok":True}
    cmd=cmd.strip()
    from app.services import telegram_research_commands as research
    if cmd=="/start":cmd="/menu"
    if cmd.split(" ",1)[0] in research.COMMANDS:
        from app.services import telegram_assistant_service as assistant
        key="research-command:"+destination_hash(token,chat)[:16]+":"+str(uid)
        if not await asyncio.to_thread(assistant.claim,key):return {"ok":True}
        async def execute():
            from app.services.telegram_alert_service import telegram_send
            try:
                if cmd.split(" ",1)[0]=="/chart":
                    from app.services import telegram_chart_snapshot as chart,assistant_research
                    asset=assistant_research.asset_name(cmd.partition(" ")[2].strip() or "gold")
                    if not asset:raise ValueError("Choose /chart gold or /chart nasdaq.")
                    status,error,mid=await asyncio.wait_for(chart.send(token,chat,asset),timeout=35)
                    await asyncio.to_thread(assistant.finish,key,status,error,mid)
                    return
                body=await asyncio.wait_for(research.run(cmd,uid,token,chat),timeout=45)
            except ValueError as exc:body=str(exc)[:300]
            except Exception:body="Research command unavailable. Check configuration or try again later."
            message="MACRO INTELLIGENCE AI\nPrivate research desk\n\n"+body[:3700]
            status,error,mid=await telegram_send(token,chat,message,research.MENU) if cmd=="/menu" else await telegram_send(token,chat,message)
            await asyncio.to_thread(assistant.finish,key,status,error,mid)
        if background is not None:background.add_task(execute)
        else:await execute()
        return {"ok":True}
    if cmd not in ("/signals","/bias","/performance","/status","/help","/ask"):
        from app.services import telegram_assistant_service as assistant
        question=cmd[5:].strip() if cmd.startswith("/ask ") else cmd
        if cmd.startswith("/") and not cmd.startswith("/ask ") and cmd!="/clear":cmd="/help"
        else:
            await assistant.accept(uid,token,chat,question,background)
            return {"ok":True}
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
    elif cmd=="/status":
        from app.services import chat_service
        results=await asyncio.gather(chat_service.native_terminal("XAUUSD"),chat_service.native_terminal("NQ"),return_exceptions=True)
        lines=[]
        for name,r in zip(("Gold · TickerAll","Nasdaq · MarginPad NAS100"),results):
            if isinstance(r,Exception):lines.append(name+": unavailable");continue
            last=(r.get("completed_m15") or [{}])[-1]
            lines.append(name+"\n  Last completed M15: "+str(last.get("datetime","unavailable"))+"\n  Learning: "+str((r.get("learning") or {}).get("state",r.get("state","unavailable"))))
        body="SYSTEM STATUS\n\n"+"\n\n".join(lines)+"\n\nResearch only; no live orders. Check the web terminal for detailed evidence."
    else:body="RESEARCH DESK\n\nAsk a market question in plain language or /ask <question>.\n\n/signals — tracked opportunities\n/bias — dated price bias\n/performance — observation counts\n/status — provider and learning state\n/clear — clear Telegram conversation\n/menu — interactive research controls\\n/help — commands"
    await deliver(key,"TEST",{"kind":"command","command":cmd},"MACRO INTELLIGENCE AI\nPrivate research desk\n────────────────────\n\n"+body,token,chat)
    return {"ok":True}

async def connection_check(register_missing=False):
    enabled,token,chat=configuration();secret=get_settings().telegram_webhook_secret
    if not enabled or not valid_config(token,chat) or not private_destination(chat) or not webhook_allowed(secret):
        return {"state":"private_destination_or_secret_required","assistant_enabled":False}
    expected="https://macro-intelligence-ai-backend.onrender.com/api/telegram/webhook"
    try:
        async with httpx.AsyncClient(timeout=10,follow_redirects=False) as client:
            response=await client.get("https://api.telegram.org/bot"+token+"/getWebhookInfo")
        p=response.json()
        if response.status_code!=200 or p.get("ok") is not True:return {"state":"webhook_check_failed","assistant_enabled":False}
        data=p.get("result") or {};url=data.get("url")
        if register_missing and (not url or url==expected and "callback_query" not in (data.get("allowed_updates") or [])):
            result=await register_webhook()
            return {"state":result["status"],"assistant_enabled":result["status"]=="registered","registered_now":result["status"]=="registered"}
        return {"state":"registered" if url==expected else "different_webhook" if url else "registration_required","assistant_enabled":url==expected,"pending_updates":data.get("pending_update_count"),"last_error_present":bool(data.get("last_error_message"))}
    except Exception:return {"state":"webhook_check_unavailable","assistant_enabled":False}
