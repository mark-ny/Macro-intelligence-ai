from typing import Literal
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, FiniteFloat
from app.deps import verify_refresh_token,verify_admin
from app.services import adaptive_model_service as model,paper_portfolio_service as paper,operations_service as ops

router=APIRouter()

@router.get("/models")
async def models(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await model.get_model(asset)

@router.get("/paper")
async def portfolio():
    return await paper.get_portfolio()

@router.post("/research/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    return {"adaptive":await model.refresh_models(),"paper":await paper.refresh_portfolio()}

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
