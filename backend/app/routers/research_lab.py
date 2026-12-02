from typing import Literal
import csv
import io
from fastapi.responses import Response
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, FiniteFloat
from app.deps import verify_refresh_token,verify_admin
from app.services import adaptive_model_service as model,paper_portfolio_service as paper,operations_service as ops

from app.services import rl_research_service as rl, model_evidence_service as evidence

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
