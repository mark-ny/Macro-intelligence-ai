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
    from app.services import broker_session_calendar as calendar,provider_continuity as continuity,terminal_live_service as live
    symbols=feed.symbols()
    references={};observed=stream.snapshot()["quotes"];sessions={}
    for symbol in symbols:
        sessions[symbol]=calendar.observed_status(calendar.status(symbol,feed.now()),observed.get(symbol,{}),"tickerall",feed.now())
    for symbol in symbols:
        try:references[symbol]=await asyncio.to_thread(continuity.gold,symbol)
        except Exception:references[symbol]=continuity.report("tickerall",symbol,None)
    return {"enabled":s.tickerall_enabled,"configured":feed.configured(),"history_enabled":s.tickerall_history_enabled,"stream_enabled":s.tickerall_stream_enabled,
            "symbols":symbols,"recovery":feed.recovery_status(),"session_calendars":{symbol:calendar.status(symbol,feed.now()) for symbol in symbols},"continuity":references,"session_evidence":sessions,"rest_references":{symbol:live.rest_snapshot(symbol) for symbol in symbols},"stream":stream.snapshot(),"jobs":await asyncio.to_thread(feed.jobs)}

@router.get("/admin/discover",dependencies=[Depends(verify_admin)])
async def discover():
    try:return await feed.discover()
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

@router.get("/admin/candles",dependencies=[Depends(verify_admin)])
async def candles(symbol:str=Query(min_length=1,max_length=80),timeframe:Frame="M15"):
    from app.services import terminal_live_service as live
    if symbol==get_settings().tickerall_gold_symbol.strip():live.touch("gold",timeframe)
    try:
        result = await asyncio.to_thread(feed.history, symbol, timeframe)
    except feed.FeedError as exc:
        raise HTTPException(409, str(exc)) from None
    if symbol == get_settings().tickerall_gold_symbol.strip():
        from app.services import gold_continuity as continuity
        alternatives = {}
        for source in ("sampled_bid", "twelve_data"):
            try:
                if source == "sampled_bid" and timeframe in continuity.ticks.FRAMES:
                    alternatives[source] = await asyncio.to_thread(continuity.ticks.read, symbol, timeframe)
                elif source == "twelve_data" and timeframe == "M15":
                    alternatives[source] = await asyncio.to_thread(continuity.read, source)
            except Exception:
                alternatives[source] = []
        result["research_bars"] = alternatives
    return result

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
async def quote_stream(request:Request, gold_only:bool=False):
    async def events():
        for _ in range(30):
            if await request.is_disconnected():break
            snapshot = stream.snapshot()
            if gold_only:
                # The watchlist needs only the configured gold bid, never account
                # information, a guessed symbol, or the full forming-candle set.
                quote = snapshot["quotes"].get(get_settings().tickerall_gold_symbol.strip())
                snapshot = {"gold": {key: quote[key] for key in ("bid","timestamp","fresh")} if quote else None}
            yield "data: "+json.dumps(snapshot,allow_nan=False)+"\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

@router.post("/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    result=await feed.scheduled()
    if feed.configured():
        from app.services import provider_health_history as health
        try:await asyncio.to_thread(health.sample,"tickerall",result,feed.now())
        except Exception:result["health_history"]="persistence_unavailable"
    # Record original provider health before considering a research fallback.
    if result.get("asset_errors") and runtime.enabled() and feed.symbols() == [learning.symbol()]:
        from app.services import gold_continuity as continuity
        try:
            # Re-check freshness at request time. Avoid waiting for another
            # three-source training cycle when the worker has usable evidence.
            alternate = continuity.fallback(result, continuity.STATUS, feed.now())
            if not alternate:
                alternate = continuity.fallback(result, await continuity.refresh(), feed.now())
            if alternate:
                result["research_fallback"] = alternate
        except Exception as exc:
            result["continuity_issue"] = type(exc).__name__
    recovery=result.get("recovery",{})
    if recovery.get("state")=="operator_action_required":
        # Durable daily dedup; never include credentials or raw upstream text.
        try:
            from app.services.telegram_alert_service import configuration,valid_config,deliver
            from app.services.signal_lifecycle_service import destination_hash
            enabled,token,chat=configuration()
            if enabled and valid_config(token,chat):
                day=feed.now().date().isoformat()
                key="broker-health:v1:"+feed.dataset()[:12]+":"+day+":"+destination_hash(token,chat)[:16]
                state,_=await deliver(key,"XAUUSD",{"kind":"broker_health","state":"operator_action_required"},
                    "Macro Intelligence AI: TickerAll Gold demo reconnection requires attention. Review broker connection diagnostics in the admin terminal. Live Gold signals remain withheld.",token,chat)
                result["health_notification"]=state
        except Exception:
            result["health_notification"]="unconfirmed"
    return result

from pydantic import BaseModel,Field

class CalendarReview(BaseModel):
    provider:Literal["tickerall","marginpad"]
    symbol:str=Field(min_length=1,max_length=80)
    document:str=Field(min_length=2,max_length=128000)

@router.post("/admin/calendar-review",dependencies=[Depends(verify_admin)])
async def calendar_review(payload:CalendarReview):
    from app.services import broker_session_calendar as calendar,marginpad_service as mp
    allowed=feed.symbols() if payload.provider=="tickerall" else [mp.symbol()]
    if payload.symbol not in allowed:raise HTTPException(422,"Exact configured instrument required")
    result=calendar.status(payload.symbol,feed.now(),payload.provider,payload.document)
    if result["mode"]!="operator_reviewed" or not result.get("reviewed_from"):raise HTTPException(422,"Valid explicit review coverage required")
    return {"state":"validated_format_only","calendar":result,"saved":False,"independently_verified":False}

from app.services import gold_broker_learning as learning,gold_broker_radar as radar,gold_broker_paper as paper,gold_broker_runtime as runtime,gold_broker_account as broker_account

@router.get("/admin/learning",dependencies=[Depends(verify_admin)])
async def learning_status():
    from app.services import gold_continuity
    return {**await asyncio.to_thread(learning.report), "continuity": gold_continuity.report()}

@router.post("/learning/refresh",dependencies=[Depends(verify_refresh_token)])
async def learning_refresh():
    from app.services import nasdaq_broker_learning as nasdaq
    # One training pipeline per scheduled slot when native Nasdaq is enabled.
    if nasdaq.symbol() and int(feed.now().timestamp())//3600%2:return await nasdaq.refresh()
    return await learning.refresh()

@router.post("/admin/learning/refresh",dependencies=[Depends(verify_admin)])
async def admin_learning_refresh():
    return await learning.refresh()

@router.get("/admin/radar",dependencies=[Depends(verify_admin)])
async def radar_status():
    return {"runtime":runtime.status(),"current":await asyncio.to_thread(radar.scan)}

@router.get("/admin/paper",dependencies=[Depends(verify_admin)])
async def paper_status():
    return await asyncio.to_thread(paper.report)

class PaperControl(BaseModel):
    paused:bool
    expected_revision:int=Field(ge=0)

@router.get("/admin/demo",dependencies=[Depends(verify_admin)])
async def demo_status():
    from app.services import gold_demo
    return await asyncio.to_thread(gold_demo.report)


@router.post("/admin/demo/control",dependencies=[Depends(verify_admin)])
async def demo_control(payload: PaperControl):
    from app.services import gold_demo
    try:
        return await gold_demo.control(payload.paused,payload.expected_revision)
    except gold_demo.Blocked:
        raise HTTPException(409,"Demo account or state changed. Refresh before continuing.") from None


@router.post("/admin/paper/control",dependencies=[Depends(verify_admin)])
async def paper_control(payload:PaperControl):
    from app.services import gold_demo
    if gold_demo.selected() and not payload.paused:
        raise HTTPException(409,"Paper entries disabled in MT5 demo mode")
    if not payload.paused and not runtime.enabled():raise HTTPException(409,"Enable live research first")
    if not await asyncio.to_thread(paper.control,payload.paused,payload.expected_revision):raise HTTPException(409,"Paper state changed; reload")
    return await asyncio.to_thread(paper.report)

@router.get("/admin/account",dependencies=[Depends(verify_admin)])
async def account_summary():
    try:return await broker_account.summary()
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

# Phases 15–18: admin-only, bounded, non-executing research controls.
from datetime import datetime
from app.services import broker_research_diagnostics as diagnostics

class PositionSizing(BaseModel):
    equity:float=Field(gt=0,le=1e9,allow_inf_nan=False)
    risk_pct:float=Field(gt=0,le=2,allow_inf_nan=False)
    entry:float=Field(gt=0,le=1e7,allow_inf_nan=False)
    stop:float=Field(gt=0,le=1e7,allow_inf_nan=False)
    contract_size:float=Field(gt=0,le=1e6,allow_inf_nan=False)
    lot_step:float=Field(ge=0.000001,le=1000,allow_inf_nan=False)
    min_lot:float=Field(ge=0.000001,le=1000,allow_inf_nan=False)
    max_lot:float=Field(ge=0.000001,le=1000,allow_inf_nan=False)
    cost_per_lot:float=Field(ge=0,le=1e6,allow_inf_nan=False)
    confirmed_usd_specs:Literal[True]

@router.post("/admin/position-size",dependencies=[Depends(verify_admin)])
async def size_position(payload:PositionSizing):
    try:return diagnostics.position_size(**payload.model_dump(exclude={"confirmed_usd_specs"}))
    except ValueError:raise HTTPException(422,"Invalid sizing inputs") from None

@router.get("/admin/coverage",dependencies=[Depends(verify_admin)])
async def coverage_status(symbol:str=Query(min_length=1,max_length=80),timeframe:Literal["M15","H1","H4"]="M15"):
    try:
        history=await asyncio.to_thread(feed.history,symbol,timeframe)
        return {"symbol":symbol,"timeframe":timeframe,**diagnostics.coverage(history["bars"],feed.FRAMES[timeframe],feed.now())}
    except (feed.FeedError,ValueError):raise HTTPException(409,"Coverage unavailable") from None

@router.get("/admin/replay",dependencies=[Depends(verify_admin)])
async def replay_history(cursor:datetime,symbol:str=Query(min_length=1,max_length=80),timeframe:Literal["M15","H1","H4"]="M15"):
    try:return await asyncio.to_thread(diagnostics.replay,symbol,timeframe,cursor)
    except (feed.FeedError,ValueError):raise HTTPException(422,"Invalid replay cursor or unavailable history") from None

@router.post("/admin/repair-gap",dependencies=[Depends(verify_admin)])
async def repair_gap(symbol:str=Query(min_length=1,max_length=80),timeframe:Frame="M15"):
    try:return await feed.repair_recent_gap(symbol,timeframe)
    except feed.FeedError as exc:raise HTTPException(409,str(exc)) from None

class ValidationRotation(BaseModel):
    expected_revision:int=Field(ge=0)

@router.post("/admin/validation/rotate",dependencies=[Depends(verify_admin)])
async def rotate_validation(payload:ValidationRotation):
    if not await asyncio.to_thread(paper.rotate_validation,payload.expected_revision):
        raise HTTPException(409,"Pause and close virtual exposure first; a different forward-screened model must exist")
    return await asyncio.to_thread(paper.report)


@router.get("/admin/synchronized-replay",dependencies=[Depends(verify_admin)])
async def synchronized_replay(cursor:datetime,symbol:str=Query(min_length=1,max_length=80)):
    try:return await asyncio.to_thread(diagnostics.synchronized_replay,symbol,cursor)
    except (feed.FeedError,ValueError):raise HTTPException(422,"Invalid replay cursor or unavailable history") from None

@router.get("/admin/paper/diagnostics",dependencies=[Depends(verify_admin)])
async def paper_diagnostics():
    def load():
        row=paper.load_state(False)
        if not row:return {"state":"disabled"}
        rows=paper.table("broker_paper_journal").in_("kind",["closed","coverage_unknown"]).order("event_at",desc=True).limit(200).execute().data
        return {"state":"observed","risk":diagnostics.portfolio_risk(row["state"],row["paused"],feed.now()),
            "journal":diagnostics.journal_summary(rows)}
    return await asyncio.to_thread(load)


@router.get("/admin/paper/learning-review",dependencies=[Depends(verify_admin)])
async def paper_learning_review():
    """Read-only post-trade diagnosis; never triggers retraining or orders."""
    from app.services import gold_paper_learning_review as review
    return await asyncio.to_thread(review.report)


@router.get("/admin/paper/learning-cycle",dependencies=[Depends(verify_admin)])
async def paper_learning_cycle_status():
    from app.services import gold_paper_adaptive_cycle as cycle
    return await asyncio.to_thread(cycle.report)


@router.post("/paper-learning/refresh",dependencies=[Depends(verify_refresh_token)])
async def paper_learning_cycle_refresh():
    from app.services import gold_paper_adaptive_cycle as cycle
    return await cycle.refresh()


@router.post("/admin/paper/learning-cycle/refresh",dependencies=[Depends(verify_admin)])
async def admin_paper_learning_cycle_refresh():
    from app.services import gold_paper_adaptive_cycle as cycle
    return await cycle.refresh()


@router.get("/admin/gold-signal-readiness",dependencies=[Depends(verify_admin)])
async def gold_signal_readiness():
    """Research-only full trade-plan envelope, never a broker order."""
    from app.services import gold_signal_readiness as readiness
    return await readiness.report()


@router.get("/admin/nasdaq-learning",dependencies=[Depends(verify_admin)])
async def nasdaq_learning_status():
    from app.services import nasdaq_broker_learning as nasdaq
    return await asyncio.to_thread(nasdaq.report)

@router.post("/admin/nasdaq-learning/refresh",dependencies=[Depends(verify_admin)])
async def nasdaq_learning_refresh():
    from app.services import nasdaq_broker_learning as nasdaq
    return await nasdaq.refresh()


@router.get("/admin/provider-quality",dependencies=[Depends(verify_admin)])
async def provider_quality():
    from app.services import provider_continuity as continuity,marginpad_service as mp
    def load():
        results=[]
        if feed.configured():
            for symbol in feed.symbols():
                for frame in ("M15","H1","H4"):
                    bars=feed.history(symbol,frame)["bars"]
                    results.append({"timeframe":frame,**continuity.quality_report("tickerall",symbol,bars,feed.FRAMES[frame],feed.now())})
        if mp.enabled():
            for frame in ("M15","H1","H4"):
                rows=mp.rows(frame,limit=600)
                bars=[{**b,"datetime":b.get("datetime",b.get("bar_start"))} for b in rows]
                bars.sort(key=lambda b:b["datetime"] or "")
                results.append({"timeframe":frame,**continuity.quality_report("marginpad",mp.symbol(),bars,feed.FRAMES[frame],feed.now())})
        try:spot=continuity.stored_spot_reference(feed.now())
        except Exception:spot=continuity.daily_spot_reference([],feed.now())
        discrepancy={"state":"unavailable","equivalent_feed_verified":False}
        if feed.configured() and get_settings().tickerall_gold_symbol.strip() in feed.symbols():
            try:discrepancy=continuity.daily_discrepancy(feed.history(get_settings().tickerall_gold_symbol.strip(),"D1")["bars"],spot,feed.now())
            except Exception:pass
        return {"reports":results,"spot_reference":spot,"daily_discrepancy":discrepancy,"cme_nq_verified":False,"live_failover_enabled":False}
    return await asyncio.to_thread(load)


@router.get("/admin/connection-check",dependencies=[Depends(verify_admin)])
async def connection_check():
    """Observe the exact existing demo account without triggering a reconnect."""
    if not feed.configured():return {"state":"configuration_required","recovery":feed.recovery_status()}
    try:
        account=await feed.account(require_hot=False)
        return {"state":"connected" if account["hot"] else "cold","account":account,"recovery":feed.recovery_status()}
    except feed.FeedError:
        return {"state":"unavailable","recovery":feed.recovery_status()}

@router.post("/admin/reconnect",dependencies=[Depends(verify_admin)])
async def reconnect():
    """Explicit recovery using server-held read-only credential; never reset quotas."""
    if not feed.configured():raise HTTPException(409,"Broker configuration required")
    try:
        account=await feed.account()
        return {"state":"connected" if account["hot"] else "cold","recovery":feed.recovery_status()}
    except feed.FeedError:
        # No raw upstream messages, passwords or account details.
        return {"state":"blocked","recovery":feed.recovery_status()}


@router.get("/admin/learning-progress",dependencies=[Depends(verify_admin)])
async def learning_progress(provider:Literal["tickerall","marginpad"]="tickerall"):
    from app.services import native_learning_progress as service
    return await asyncio.to_thread(service.report,provider)

@router.get("/admin/provider-health",dependencies=[Depends(verify_admin)])
async def provider_health(provider:Literal["tickerall","marginpad"]="tickerall"):
    from app.services import provider_health_history as health
    return await asyncio.to_thread(health.report,provider,feed.now())


@router.get("/admin/cross-asset-confirmation",dependencies=[Depends(verify_admin)])
async def cross_asset_confirmation():
    from app.services import cross_asset_confirmation as service
    return await asyncio.to_thread(service.report)
