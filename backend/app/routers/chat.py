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
