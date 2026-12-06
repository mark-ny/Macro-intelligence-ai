import time
import logging
from typing import Literal
from collections import defaultdict

from fastapi import APIRouter, HTTPException, Request, Depends
from app.deps import verify_admin
from pydantic import BaseModel, Field

from app.services import chat_service

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory per-IP rate limit. Good enough for a single-instance free-tier
# deploy (Render's WEB_CONCURRENCY=1 here) — resets on redeploy/restart,
# and wouldn't hold up across multiple instances, but it's a real bound on
# API spend from anonymous visitors without adding a dependency or forcing
# a login just to use the chat widget.
_RATE_LIMIT = 20
_RATE_WINDOW_SECONDS = 3600
_hits: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    if len(_hits) >= 10000:
        for ip in list(_hits):
            if not any(now - t < _RATE_WINDOW_SECONDS for t in _hits[ip]):
                del _hits[ip]
        if len(_hits) >= 10000 and client_ip not in _hits:
            raise HTTPException(status_code=429, detail="Chat is busy — try again later.")
    recent = [t for t in _hits[client_ip] if now - t < _RATE_WINDOW_SECONDS]
    if len(recent) >= _RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Too many messages — try again in a bit.")
    recent.append(now)
    _hits[client_ip] = recent


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    mode: Literal["quick","research"] = "research"
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=40)


@router.post("/message")
async def send_message(request: ChatRequest, http_request: Request):
    return await respond(request,http_request,False)


@router.post("/admin/message",dependencies=[Depends(verify_admin)])
async def admin_message(request: ChatRequest, http_request: Request):
    return await respond(request,http_request,True)


async def respond(request: ChatRequest,http_request: Request,private: bool):
    client_ip = http_request.client.host if http_request.client else "unknown"
    _check_rate_limit(client_ip)
    if sum(len(m.content) for m in request.messages) > 24000:
        raise HTTPException(status_code=413, detail="Conversation is too large.")

    try:
        reply = await chat_service.get_chat_response(
            [{"role": m.role, "content": m.content} for m in request.messages],private=private,**({"mode":"quick"} if request.mode=="quick" else {})
        )
        return {"reply": reply}
    except chat_service.ChatNotConfigured as exc:
        raise HTTPException(status_code=503, detail="AI assistant is not configured.") from exc
    except chat_service.ChatRateLimited as exc:
        raise HTTPException(status_code=429, detail="AI request quota reached. Try again later.") from exc
    except Exception as exc:
        logger.warning("Chat assistant request failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Chat assistant is temporarily unavailable.") from exc

@router.get("/admin/research/{asset}",dependencies=[Depends(verify_admin)])
async def native_research(asset:Literal["XAUUSD","NAS100"]):
    from app.services import assistant_research
    return await assistant_research.desk(asset)


@router.post("/admin/chart-image",dependencies=[Depends(verify_admin)])
async def chart_image(request:Request):
    import base64,binascii,json
    _check_rate_limit(request.client.host if request.client else "unknown")
    chunks=[];size=0
    async for chunk in request.stream():
        size+=len(chunk)
        if size>1400000:raise HTTPException(413,"Screenshot too large")
        chunks.append(chunk)
    try:
        body=json.loads(b"".join(chunks))
        if not isinstance(body,dict) or set(body)!={"question","mime","image"}:raise ValueError()
        if not isinstance(body["image"],str) or len(body["image"])>1333336:raise ValueError()
        image=base64.b64decode(body["image"],validate=True)
        return {"reply":await chat_service.analyze_chart_image(body["question"],body["mime"],image),"source":"user-uploaded screenshot, not live market evidence"}
    except (ValueError,TypeError,KeyError,binascii.Error):raise HTTPException(400,"Invalid PNG or JPEG screenshot") from None
    except chat_service.ChatRateLimited:raise HTTPException(429,"AI request quota reached") from None
    except chat_service.ChatNotConfigured:raise HTTPException(503,"Configured free vision model required") from None
    except Exception:raise HTTPException(502,"Screenshot analysis unavailable") from None


@router.get("/admin/quota",dependencies=[Depends(verify_admin)])
async def quota():
    from datetime import datetime,timezone,timedelta
    import asyncio
    from app.config import get_settings
    from app.database import get_supabase
    now=datetime.now(timezone.utc);s=get_settings()
    def read():
        rows=get_supabase().table("openrouter_request_events").select("requested_at").gt("requested_at",(now-timedelta(days=1)).isoformat()).order("requested_at",desc=True).limit(100).execute().data
        recent=sum(datetime.fromisoformat(x["requested_at"].replace("Z","+00:00"))>now-timedelta(minutes=1) for x in rows)
        return {"reserved_last_24h":len(rows),"limit_24h":max(0,min(50,s.openrouter_requests_per_day)),"reserved_last_minute":recent,"limit_minute":max(0,min(20,s.openrouter_requests_per_minute)),"checked_at":now.isoformat(),"methodology":"Shared internal request reservations, not OpenRouter's remaining provider quota."}
    return await asyncio.to_thread(read)


class SharedHistory(BaseModel):
    revision:int=Field(ge=0)
    messages:list[ChatMessage]=Field(max_length=12)

@router.post("/admin/telegram-link")
async def link_issue(user:str=Depends(verify_admin)):
    from app.services import assistant_link
    from fastapi.responses import JSONResponse
    import asyncio
    try:return JSONResponse({"code":await asyncio.to_thread(assistant_link.issue,user),"expires_seconds":300},headers={"Cache-Control":"no-store"})
    except ValueError:raise HTTPException(409,"Private destination unavailable or already linked") from None

@router.get("/admin/telegram-link")
async def link_status(user:str=Depends(verify_admin)):
    from app.services import assistant_link
    from fastapi.responses import JSONResponse
    import asyncio
    try:return JSONResponse(await asyncio.to_thread(assistant_link.status,user),headers={"Cache-Control":"no-store"})
    except ValueError:raise HTTPException(409,"Private destination unavailable") from None

@router.delete("/admin/telegram-link")
async def link_delete(user:str=Depends(verify_admin)):
    from app.services import assistant_link
    import asyncio
    try:await asyncio.to_thread(assistant_link.unlink,user)
    except ValueError:raise HTTPException(409,"Private destination unavailable") from None
    return {"linked":False}

@router.put("/admin/telegram-link/history")
async def link_history(request:SharedHistory,user:str=Depends(verify_admin)):
    from app.services import assistant_link
    import asyncio
    try:
        ok=await asyncio.to_thread(assistant_link.publish,user,request.revision,[{"role":m.role,"content":m.content} for m in request.messages])
        if not ok:raise HTTPException(409,"Shared history changed; reload before saving")
    except PermissionError:raise HTTPException(403,"Linked account and enabled memory required") from None
    except ValueError:raise HTTPException(400,"Invalid shared history") from None
    return {"saved":True}


def stream_response(request:ChatRequest,http_request:Request,private:bool):
    import json,asyncio
    from fastapi.responses import StreamingResponse
    _check_rate_limit(http_request.client.host if http_request.client else "unknown")
    if sum(len(m.content) for m in request.messages)>24000:raise HTTPException(413,"Conversation is too large.")
    async def generate():
        try:
            async with asyncio.timeout(100):
                async for event in chat_service.stream_chat([{"role":m.role,"content":m.content} for m in request.messages],private=private,mode=request.mode):
                    yield json.dumps(event,ensure_ascii=False)+"\n"
        except chat_service.ChatRateLimited:yield '{"type":"error","text":"Shared AI quota reached."}\n'
        except Exception:yield '{"type":"error","text":"Streaming unavailable or interrupted. Retry in standard mode."}\n'
    return StreamingResponse(generate(),media_type="application/x-ndjson",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

@router.post("/stream")
async def public_stream(request:ChatRequest,http_request:Request):
    return stream_response(request,http_request,False)

@router.post("/admin/stream",dependencies=[Depends(verify_admin)])
async def private_stream(request:ChatRequest,http_request:Request):
    return stream_response(request,http_request,True)


class SpeechRequest(BaseModel):
    text:str=Field(min_length=1,max_length=1000)

@router.post("/admin/voice/transcribe",dependencies=[Depends(verify_admin)])
async def website_transcribe(request:Request):
    from app.services import telegram_voice
    _check_rate_limit(request.client.host if request.client else "unknown")
    mime=request.headers.get("content-type","").split(";",1)[0].strip().lower()
    fmt={"audio/ogg":"ogg","audio/webm":"webm","audio/wav":"wav","audio/x-wav":"wav"}.get(mime)
    if not fmt:raise HTTPException(415,"Unsupported audio format")
    audio=await request.body()
    if len(audio)>240000:raise HTTPException(413,"Recording too large")
    try:return {"text":await telegram_voice.transcribe_audio(audio,fmt)}
    except ValueError:raise HTTPException(400,"No usable recording or transcript") from None
    except chat_service.ChatRateLimited:raise HTTPException(429,"Shared AI quota reached") from None
    except chat_service.ChatNotConfigured:raise HTTPException(503,"Voice provider not configured") from None
    except Exception:raise HTTPException(502,"Transcription temporarily unavailable") from None

@router.post("/admin/voice/speak",dependencies=[Depends(verify_admin)])
async def website_speak(request:SpeechRequest,http_request:Request):
    from fastapi.responses import Response
    from app.services import telegram_voice
    _check_rate_limit(http_request.client.host if http_request.client else "unknown")
    try:
        audio=await telegram_voice.synthesize(request.text)
        return Response(audio,media_type="audio/mpeg",headers={"Cache-Control":"no-store"})
    except ValueError:raise HTTPException(400,"Invalid speech text") from None
    except chat_service.ChatRateLimited:raise HTTPException(429,"Shared AI quota reached") from None
    except chat_service.ChatNotConfigured:raise HTTPException(503,"Configured speech voice required") from None
    except Exception:raise HTTPException(502,"Speech temporarily unavailable") from None
