from typing import Literal
import asyncio
import json
from fastapi import APIRouter,Depends,Query,HTTPException,Request
from fastapi.responses import StreamingResponse
from app.config import get_settings
from app.deps import verify_admin,verify_refresh_token
from app.services import tickerall_service as feed,tickerall_stream as stream

router=APIRouter()
Frame=Literal["M1","M5","M15","M30","H1","H4","D1","W1","MN1"]

@router.get("/admin/status",dependencies=[Depends(verify_admin)])
async def status():
    s=get_settings()
    return {"enabled":s.tickerall_enabled,"configured":feed.configured(),"history_enabled":s.tickerall_history_enabled,"stream_enabled":s.tickerall_stream_enabled,
            "symbols":feed.symbols(),"stream":stream.snapshot(),"jobs":await asyncio.to_thread(feed.jobs)}

@router.get("/admin/discover",dependencies=[Depends(verify_admin)])
async def discover():
    try:return await feed.discover()
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

@router.get("/admin/candles",dependencies=[Depends(verify_admin)])
async def candles(symbol:str=Query(min_length=1,max_length=80),timeframe:Frame="M15"):
    try:return await asyncio.to_thread(feed.history,symbol,timeframe)
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

@router.post("/admin/backfill",dependencies=[Depends(verify_admin)])
async def backfill(symbol:str=Query(min_length=1,max_length=80),timeframe:Frame="M15"):
    try:return await feed.backfill(symbol,timeframe)
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

@router.post("/admin/recent",dependencies=[Depends(verify_admin)])
async def recent(symbol:str=Query(min_length=1,max_length=80),timeframe:Frame="M15"):
    try:return await feed.recent(symbol,timeframe)
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

# Bounded authenticated SSE; reconnect requires a fresh admin session.
@router.get("/admin/stream",dependencies=[Depends(verify_admin)])
async def quote_stream(request:Request):
    async def events():
        for _ in range(30):
            if await request.is_disconnected():break
            yield "data: "+json.dumps(stream.snapshot(),allow_nan=False)+"\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

@router.post("/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    return await feed.scheduled()
