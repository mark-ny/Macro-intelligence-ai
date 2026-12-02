from datetime import datetime,timezone
from uuid import UUID
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel,Field,AwareDatetime,FiniteFloat
from app.deps import verify_refresh_token,verify_admin
from app.services import advanced_ict_service as ict, macro_context_service as macro, research_forecast_service as research

from app.services import institutional_macro_service as institutional, calibrated_model_service as calibration, ensemble_research_service as ensemble

from app.services import ict_workspace_service as workspace, research_desk_service as desk

router=APIRouter()

class Expectation(BaseModel):
    event_name: str=Field(min_length=1,max_length=120)
    release_at: AwareDatetime
    unit: str=Field(min_length=1,max_length=40)
    expected: FiniteFloat
    expectation_source: str=Field(min_length=3,max_length=300)

class Actual(BaseModel):
    actual: FiniteFloat
    actual_source: str=Field(min_length=3,max_length=300)

@router.get("/macro")
async def macro_context():
    return await macro.get_context()

@router.get("/ict")
async def advanced_ict(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await ict.get_advanced(asset)

@router.post("/intraday/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_intraday():
    return await ict.refresh_intraday()

@router.post("/expectations",dependencies=[Depends(verify_admin)])
async def expectation(payload:Expectation):
    try: return macro.save_expectation(payload.model_dump())
    except ValueError as exc: raise HTTPException(400,str(exc)) from None
    except Exception: raise HTTPException(409,"Expectation could not be recorded") from None

@router.post("/expectations/{event_id}/actual",dependencies=[Depends(verify_admin)])
async def actual(event_id:UUID,payload:Actual):
    try: return macro.save_actual(str(event_id),payload.model_dump())
    except ValueError as exc: raise HTTPException(400,str(exc)) from None

@router.get("/agents")
async def agents(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    r=await research.get_research(asset)
    a=await ict.get_advanced(asset)
    m=await macro.get_context()
    latest=r["latest"]
    factors=latest["factors"] if latest else {}
    def agent(keys):
        values=[factors[k] for k in keys if factors.get(k) is not None]
        return {"state":"available" if values else "unavailable","score":round(sum(values)/len(values),3) if values else None,"inputs":{k:factors.get(k) for k in keys}}
    return {"asset":asset,"macro_agent":{"state":"context_only","score":None,"inputs":{"note":"Macro observations do not set direction"}},
            "structure_agent":agent(["structure","liquidity","timeframes","intermarket","learning"]),
            "liquidity_agent":{"nearest":a["liquidity"][:3],"as_of":a["daily_as_of"]},
            "event_risk_agent":{"known_surprises":len([s for s in m["surprises"] if s["actual"] is not None])},
            "risk_agent":{"coverage":latest["coverage"] if latest else None,"observed_at":latest["observation_date"] if latest else None},
            "synthesis":latest["decision"] if latest else None,"mode":"deterministic specialist research, no autonomous execution"}


@router.get("/institutional")
async def institutional_macro():
    return await institutional.get_institutional()

@router.get("/competition")
async def competition(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await ensemble.get_competition(asset)

@router.post("/institutional/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_institutional():
    return await institutional.refresh_institutional()

@router.post("/competition/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_competition():
    trained=await calibration.refresh_calibrated()
    return {"calibrated":trained,"competition":await ensemble.refresh_ensemble()}


@router.get("/workspace")
async def ict_workspace(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await workspace.get_workspace(asset)

@router.post("/peers/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_peers():
    return await workspace.refresh_peers()

@router.get("/desk")
async def research_desk(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    return await desk.get_desk(asset)

@router.post("/desk/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh_desk():
    return await desk.refresh_desk()


@router.get("/terminal")
async def terminal(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    from app.services.terminal_service import terminal as build_terminal
    return await build_terminal(asset)

@router.get("/intraday-models")
async def intraday_models(asset:str=Query("XAUUSD",pattern="^(XAUUSD|NQ)$")):
    from app.services.intraday_models_service import get_models
    return await get_models(asset)

@router.post("/fast-scan/refresh",dependencies=[Depends(verify_refresh_token)])
async def fast_scan_refresh():
    from app.services.fast_scan_service import refresh
    return await refresh()

@router.get("/fast-scan/status")
async def fast_scan_status():
    from app.services.fast_scan_service import status
    return await status()
