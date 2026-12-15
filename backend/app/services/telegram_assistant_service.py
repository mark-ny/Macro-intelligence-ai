"""Private Telegram assistant adapter. Shared chat engine, bounded context and durable update dedup."""
import asyncio,time
from collections import deque
from datetime import datetime,timezone
from app.database import get_supabase
from app.services import chat_service
from app.services.telegram_alert_service import telegram_send
from app.services.signal_lifecycle_service import destination_hash

LOCK=asyncio.Lock()
HITS=deque()
HISTORY=[]
SCOPE=None
LAST=0.
LAST_LINKED=None
def claim(key):
    return bool(get_supabase().table("telegram_alert_deliveries").upsert(
        {"alert_key":key,"asset":"TEST","payload":{"kind":"assistant_reply"},"status":"sending"},
        on_conflict="alert_key",ignore_duplicates=True).execute().data)
def finish(key,status,error,mid):
    get_supabase().table("telegram_alert_deliveries").update(
        {"status":status,"error_code":error,"message_id":mid,"finished_at":datetime.now(timezone.utc).isoformat()}
    ).eq("alert_key",key).eq("status","sending").execute()

def briefing(text):
    # Telegram plain text (no parse_mode); format without injecting HTML/Markdown.
    s=text.strip().replace("\r\n","\n")
    return "MACRO INTELLIGENCE AI\nResearch assistant\n────────────────────\n\n"+s[:3800]

async def answer(key,token,chat,question,spoken=False):
    global SCOPE,LAST,LAST_LINKED
    spoken_reply=None
    if LOCK.locked():
        body=briefing("An analysis is in progress. Please send your question again after the current response.")
    else:
        async with LOCK:
            t=time.monotonic();scope=destination_hash(token,chat)
            if SCOPE!=scope or t-LAST>7200:
                HISTORY.clear();HITS.clear();SCOPE=scope
                try:
                    from app.services import telegram_research_state as store
                    _,saved=await asyncio.to_thread(store.load,scope)
                    if saved["memory"]:HISTORY.extend(saved["history"][-24:])
                except Exception:pass
            # Refresh linked history on each turn; use revision guard for writes.
            linked_revision=None;linked_user=None
            try:
                from app.services import telegram_research_state as store
                revision,saved=await asyncio.to_thread(store.load,scope)
                if saved.get("linked_user"):
                    linked_user=saved["linked_user"];linked_revision=revision
                    HISTORY[:]=saved["history"][-12:] if saved["memory"] else []
                elif LAST_LINKED is not None:HISTORY.clear()
                LAST_LINKED=linked_user
            except Exception:
                if LAST_LINKED is not None:HISTORY.clear()
            LAST=t
            if question=="/clear":
                HISTORY.clear()
                try:
                    from app.services import telegram_research_state as store
                    await asyncio.to_thread(store.clear_history,scope)
                    body=briefing("Conversation cleared. Your next question starts a new research session.")
                except Exception:body=briefing("In-memory conversation cleared; persisted memory could not be verified as cleared.")
            else:
                while HITS and t-HITS[0]>=3600:HITS.popleft()
                if len(HITS)>=20 or HITS and t-HITS[-1]<5:
                    body=briefing("Request limit reached. The shared AI service has a limited free quota; please try again later.")
                else:
                    HITS.append(t)
                    message={"role":"user","content":question}
                    try:
                        reply=await asyncio.wait_for(chat_service.get_chat_response([*HISTORY[-(10 if linked_user else 22):],message],private=True),timeout=55)
                        body=briefing(reply)
                        spoken_reply=reply
                        HISTORY.extend([message,{"role":"assistant","content":reply[:4000]}]);del HISTORY[:-(12 if linked_user else 24)]
                        try:
                            from app.services import telegram_research_state as store
                            if linked_user:
                                from app.services import assistant_link
                                if not await asyncio.to_thread(assistant_link.publish,linked_user,linked_revision,[{"role":m["role"],"content":m["content"][:2000]} for m in HISTORY[-12:]]):body+="\n\nShared history changed during this reply; reload the shared thread."
                            else:await asyncio.to_thread(store.persist_history,scope,HISTORY)
                        except Exception:pass
                    except chat_service.ChatNotConfigured:body=briefing("Assistant unavailable. The server AI configuration needs attention.")
                    except chat_service.ChatRateLimited:body=briefing("Assistant quota reached. Existing market reports remain available through /status and /signals.")
                    except asyncio.TimeoutError:body=briefing("The analysis exceeded its response deadline. Please ask a narrower question.")
                    except Exception:body=briefing("Analysis temporarily unavailable. No current market conclusions can be verified.")
    status,error,mid=await telegram_send(token,chat,body)
    await asyncio.to_thread(finish,key,status,error,mid)
    if spoken and spoken_reply and status=="sent":
        try:
            from app.services import telegram_voice
            await telegram_voice.speak(token,chat,spoken_reply)
        except Exception:pass

async def accept(update_id,token,chat,question,background=None):
    if not isinstance(question,str) or not 1<=len(question.strip())<=2000:return
    key="assistant:"+destination_hash(token,chat)[:16]+":"+str(update_id)
    if not await asyncio.to_thread(claim,key):return
    if background is not None:background.add_task(answer,key,token,chat,question.strip())
    else:await answer(key,token,chat,question.strip())
