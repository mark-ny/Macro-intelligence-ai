import asyncio
from typing import Literal
from uuid import UUID
from fastapi import HTTPException
from datetime import date
import csv
import io
from fastapi.responses import Response
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, FiniteFloat
from app.deps import verify_refresh_token,verify_admin
from app.services import adaptive_model_service as model,paper_portfolio_service as paper,operations_service as ops

from app.services import rl_research_service as rl, model_evidence_service as evidence

from app.services import strategy_lab_service as strategies
from app.services import trading_academy_service as academy, market_replay_service as replay

router=APIRouter()

@router.get("/models")
async def models(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await model.get_model(asset)

@router.get("/reinforcement")
async def reinforcement(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await rl.get_model(asset)

@router.get("/evidence")
async def forward_evidence(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    result=await evidence.get_evidence(asset)
    result["trained_diagnostics"]=[await evidence.get_evidence(asset,v) for v in evidence.DIAGNOSTIC_MODELS.values()]
    return result

@router.get("/paper")
async def portfolio():
    return await paper.get_portfolio()

@router.get("/paper/report.csv")
async def portfolio_report():
    portfolio=await paper.get_portfolio()
    buf=io.StringIO()
    columns=["asset","direction","status","generated_at","entry_date","exit_date","entry_price","exit_price","net_pnl_usd"]
    writer=csv.DictWriter(buf,fieldnames=columns,extrasaction="ignore")
    writer.writeheader()
    writer.writerows(portfolio["positions"])
    return Response(buf.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=paper-positions-recent.csv","Cache-Control":"no-store"})

@router.post("/research/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    return {"adaptive":await model.refresh_models(),"reinforcement":await rl.refresh_rl(),"diagnostics":await evidence.refresh_model_diagnostics(),"paper":await paper.refresh_portfolio()}

@router.get("/admin/status",dependencies=[Depends(verify_admin)])
async def status():
    return await ops.status()

class RunReport(BaseModel):
    run_id:str=Field(pattern=r"^\d{1,24}$")
    attempt:int=Field(ge=1,le=1000)
    result:Literal["success","failure","cancelled"]

@router.post("/run-report",dependencies=[Depends(verify_refresh_token)])
async def run_report(payload:RunReport):
    return ops.report_run(**payload.model_dump())


@router.get("/strategies")
async def strategy_lab():
    return await strategies.get_strategies()

@router.post("/strategies/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_strategies():
    return await strategies.refresh_strategies()

@router.get("/strategies/report.csv")
async def strategy_report():
    report=await strategies.get_strategies()
    buf=io.StringIO()
    columns=["strategy","asset","observation_date","generated_at","direction","status","stop","target","net_pnl_usd","closed_at"]
    writer=csv.DictWriter(buf,fieldnames=columns,extrasaction="ignore")
    writer.writeheader()
    for portfolio in report["portfolios"]:
        writer.writerows(portfolio["journal"])
    return Response(buf.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=strategy-journal-recent.csv","Cache-Control":"no-store"})


@router.get("/academy")
async def academy_status(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await academy.get_academy(asset)

@router.post("/academy/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_academy():
    return await academy.refresh_academy()

@router.post("/academy/{asset}/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_academy_asset(asset:Literal["XAUUSD","NQ"]):
    return await academy.refresh_academy(asset)

@router.get("/replay/range")
async def replay_range(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await replay.replay_range(asset)

@router.get("/replay")
async def replay_session(start:date,asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$"),
                         index:int=Query(0,ge=0,lt=90),
                         strategy:Literal["structure_target_v1","scaled_exit_v1","displacement_v1"]="structure_target_v1"):
    return await replay.get_replay(asset,start.isoformat(),index,strategy)


@router.get("/continuous-learning")
async def learning_report(asset:Literal["XAUUSD","NQ"]="XAUUSD"):
    from app.services.continuous_learning_service import get_learning
    return await get_learning(asset)

@router.post("/continuous-learning/{asset}/refresh",dependencies=[Depends(verify_refresh_token)])
async def learning_refresh(asset:Literal["XAUUSD","NQ"]):
    from app.services.continuous_learning_service import refresh_learning
    return await refresh_learning(asset)

@router.get("/intraday-learning")
async def intraday_learning(asset:Literal["XAUUSD","NQ"]="XAUUSD"):
    from app.services.intraday_learning_service import report
    return await report(asset)

@router.post("/intraday-learning/{asset}/refresh",dependencies=[Depends(verify_refresh_token)])
async def intraday_learning_refresh(asset:Literal["XAUUSD","NQ"]):
    from app.services.intraday_learning_service import refresh
    return await refresh(asset)

class ShadowReview(BaseModel):
    operation:Literal["select","rollback"]
    cohort_id:UUID|None=None
    note:str=Field(min_length=8,max_length=500)
    expected_revision:int=Field(ge=0)

@router.get("/shadow-model")
async def shadow_model(asset:Literal["XAUUSD","NQ"]="XAUUSD"):
    from app.services.shadow_model_service import shadow_status
    return await shadow_status(asset)

@router.post("/admin/shadow-model/{asset}",dependencies=[Depends(verify_admin)])
async def shadow_review(asset:Literal["XAUUSD","NQ"],payload:ShadowReview):
    from app.services.shadow_model_service import review
    if len(payload.note.strip())<8 or (payload.operation=="select" and payload.cohort_id is None):raise HTTPException(422,"Complete review details")
    try:return review(asset,**payload.model_dump())
    except ValueError as exc:raise HTTPException(409,str(exc)) from None


class AcademyReview(BaseModel):
    note:str=Field(min_length=20,max_length=1000)

@router.post("/admin/academy/{asset}/review",dependencies=[Depends(verify_admin)])
async def academy_review(asset:Literal["XAUUSD","NQ"],payload:AcademyReview):
    try:return await academy.record_review(asset,payload.note)
    except ValueError as exc:raise HTTPException(409,str(exc)) from None


@router.get("/admin/native-academy/{track}",dependencies=[Depends(verify_admin)])
async def native_academy_status(track:Literal["gold","nasdaq"]):
    from app.services import native_academy
    return await asyncio.to_thread(native_academy.report,track)

@router.post("/native-academy/refresh",dependencies=[Depends(verify_refresh_token)])
async def native_academy_refresh():
    from app.services import native_academy
    return await native_academy.refresh()

@router.post("/admin/native-academy/{track}/review",dependencies=[Depends(verify_admin)])
async def native_academy_review(track:Literal["gold","nasdaq"],payload:AcademyReview):
    from app.services import native_academy
    try:return await asyncio.to_thread(native_academy.review,track,payload.note)
    except ValueError as exc:raise HTTPException(409,str(exc)) from None


@router.get("/learning-health")
async def learning_health():
    from app.services.learning_health_service import report
    return await report()

@router.post("/calibration-shadow/refresh",dependencies=[Depends(verify_refresh_token)])
async def calibration_shadow_refresh():
    from app.services.calibrated_model_service import refresh_calibrated
    return await refresh_calibrated(shadow=True)

@router.post("/learning-health/refresh",dependencies=[Depends(verify_refresh_token)])
async def learning_health_refresh():
    from app.services.learning_health_service import scheduled_check
    return await scheduled_check()
