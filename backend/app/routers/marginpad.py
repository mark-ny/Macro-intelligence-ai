from typing import Literal
import asyncio
from fastapi import APIRouter,Depends,HTTPException,Query
from app.deps import verify_admin,verify_refresh_token
from app.services import marginpad_service as mp,marginpad_learning as learning,marginpad_derivatives as derivatives,marginpad_context_learning as context,marginpad_validation as validation

router=APIRouter()
Frame=Literal["M1","M5","M15","M30","H1","H4","D1"]
Mode=Literal["recent","backfill","repair"]

@router.get("/admin/status",dependencies=[Depends(verify_admin)])
async def status():
    from app.services import broker_session_calendar as calendar,terminal_live_service as live
    result=await asyncio.to_thread(mp.status)
    if mp.enabled():result["session_evidence"]=calendar.observed_status(result.get("session_calendar",{}),live.snapshot("nasdaq","M15",activate=False)["quote"],"marginpad",mp.now())
    return result
@router.get("/admin/candles",dependencies=[Depends(verify_admin)])
async def candles(frame:Frame="M15"):
    from app.services import terminal_live_service as live
    live.touch("nasdaq",frame)
    return {"symbol":mp.symbol(),"frame":frame,"bars":await asyncio.to_thread(mp.rows,frame,600)}
@router.get("/admin/discover",dependencies=[Depends(verify_admin)])
async def discover():
    try:return {"markets":await mp.discover(),"documented_symbol":"NAS100"}
    except mp.MarginError as exc:raise HTTPException(409,str(exc)) from None
@router.post("/admin/collect",dependencies=[Depends(verify_admin)])
async def collect(frame:Frame="M15",mode:Mode="recent"):
    try:return await mp.collect(frame,mode)
    except mp.MarginError as exc:raise HTTPException(409,str(exc)) from None
@router.get("/admin/learning",dependencies=[Depends(verify_admin)])
async def learn_status():return await asyncio.to_thread(learning.report)
@router.post("/admin/learning/refresh",dependencies=[Depends(verify_admin)])
async def learn_refresh():return await learning.refresh()
@router.get("/admin/derivatives",dependencies=[Depends(verify_admin)])
async def derivatives_status():return await asyncio.to_thread(derivatives.report)
@router.post("/admin/derivatives/refresh",dependencies=[Depends(verify_admin)])
async def derivatives_refresh():return await derivatives.collect()
@router.get("/admin/context",dependencies=[Depends(verify_admin)])
async def context_status():return await asyncio.to_thread(context.report)
@router.get("/admin/validation",dependencies=[Depends(verify_admin)])
async def validation_status():return await asyncio.to_thread(validation.report)
@router.post("/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    result=await mp.scheduled()
    if mp.enabled():
        from app.services import provider_health_history as health
        try:await asyncio.to_thread(health.sample,"marginpad",result,mp.now())
        except Exception:result["health_history"]="persistence_unavailable"
    return result
@router.post("/learning/refresh",dependencies=[Depends(verify_refresh_token)])
async def scheduled_learning():return await learning.refresh()
@router.post("/derivatives/refresh",dependencies=[Depends(verify_refresh_token)])
async def scheduled_derivatives():
    if not mp.enabled():return {"state":"disabled","asset_errors":{}}
    if mp.now().hour!=16:
        existing=await asyncio.to_thread(derivatives.report)
        if existing["state"]!="collecting":return {"state":"outside_daily_context_slot","asset_errors":{}}
    collected=await derivatives.collect()
    trained=await context.refresh()
    return {"collection":collected,"context_learning":trained,"asset_errors":{}}
@router.post("/validation/refresh",dependencies=[Depends(verify_refresh_token)])
async def scheduled_validation():return await validation.refresh()

@router.get("/admin/comparison",dependencies=[Depends(verify_admin)])
async def comparison_status():
    from app.services import marginpad_comparison as comparison
    return await asyncio.to_thread(comparison.compare)

@router.get("/admin/quote",dependencies=[Depends(verify_admin)])
async def quote():return await mp.quote()


@router.get("/admin/connection",dependencies=[Depends(verify_admin)])
async def connection():
    return await mp.connection_check()

@router.post("/readiness/refresh",dependencies=[Depends(verify_refresh_token)])
async def readiness():
    """Production verification only, no trading and no secret values."""
    connection=await mp.connection_check()
    if not connection["enabled"]:return {"state":"disabled","connection":connection,"asset_errors":{}}
    stored=await asyncio.to_thread(mp.status)
    model=await asyncio.to_thread(learning.report)
    latest=model.get("history",[])
    audit=(latest[0].get("historical") or {}).get("learning_audit",{}) if latest else {}
    return {"state":"checked","connection":connection,"coverage":stored.get("counts",{}),
        "learning":{"cohorts":len(latest),"audit":audit},"asset_errors":{}}

@router.get("/admin/live-chart",dependencies=[Depends(verify_admin)])
async def live_chart(frame:Frame="M15"):
    from app.services import terminal_live_service as live
    return live.snapshot("nasdaq",frame)


@router.get("/admin/paper",dependencies=[Depends(verify_admin)])
async def paper_report():
    from app.services import marginpad_paper as paper
    return await asyncio.to_thread(paper.report)

@router.get("/admin/radar",dependencies=[Depends(verify_admin)])
async def research_radar():
    from app.services import marginpad_paper as paper
    return await asyncio.to_thread(paper.radar)

@router.post("/paper/refresh",dependencies=[Depends(verify_refresh_token)])
async def paper_refresh():
    from app.services import marginpad_paper as paper
    return await paper.refresh()


@router.get("/admin/context-sequential",dependencies=[Depends(verify_admin)])
async def context_sequential_report():
    from app.services import marginpad_context_sequential as learner
    return await asyncio.to_thread(learner.report)

@router.post("/context-sequential/refresh",dependencies=[Depends(verify_refresh_token)])
async def context_sequential_refresh():
    from app.services import marginpad_context_sequential as learner
    return await learner.refresh()


@router.get("/admin/replay",dependencies=[Depends(verify_admin)])
async def replay(index:int=Query(95,ge=95,le=2399)):
    from app.services import marginpad_replay as service
    return await asyncio.to_thread(service.replay,index)


@router.get("/admin/research-report",dependencies=[Depends(verify_admin)])
async def research_report():
    from app.services import marginpad_research_report as service
    return await asyncio.to_thread(service.report)


@router.get("/admin/cme-positioning",dependencies=[Depends(verify_admin)])
async def cme_positioning():
    from app.services import cme_positioning as service
    return await service.report()
