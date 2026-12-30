from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from app.request_limits import BoundedRequestBody
from starlette.requests import Request
import logging
import os

from app.config import get_settings
from app.services.data_status_service import get_data_status
from app.services import macro_indicators_service
from app.deps import verify_refresh_token
from app.scheduler import shutdown_scheduler, start_scheduler
from app.services import tickerall_service,tickerall_stream,gold_broker_runtime,terminal_live_service
from app.routers import (
    ai_decision,
    intelligence,
    research_lab,
    chat,
    dxy,
    history,
    ict,
    ipda,
    macro_analysis,
    market_data,
    news,
    notifications,
    performance,
    rates,
    settings as settings_router,
    top_down,
    treasury,
    telegram,
    broker_data,
    marginpad,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    recovery = bool(settings.fast_scan_enabled and settings.twelvedata_api_key)
    if settings.enable_internal_scheduler or recovery:
        start_scheduler(full_refresh=settings.enable_internal_scheduler, price_recovery=recovery)
    tickerall_service.start_recovery()
    tickerall_stream.start()
    gold_broker_runtime.start()
    terminal_live_service.start()
    try:
        yield
    finally:
        await terminal_live_service.stop()
        await gold_broker_runtime.stop()
        await tickerall_stream.stop()
        await tickerall_service.stop_recovery()
        if settings.enable_internal_scheduler or recovery:
            shutdown_scheduler()


app = FastAPI(
    title="Macro Intelligence AI",
    description="Institutional-grade macro intelligence for Gold (XAU/USD) and Nasdaq (NQ).",
    version="0.1.0",
    lifespan=lifespan,
)

@app.exception_handler(Exception)
async def safe_unhandled_error(request: Request, exc: Exception):
    logging.getLogger(__name__).error("Unhandled %s on %s", type(exc).__name__, request.url.path)
    return JSONResponse(status_code=500,content={"detail":"Internal service error"},headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","X-Frame-Options":"DENY"})

@app.exception_handler(RequestValidationError)
async def safe_validation_error(request:Request,exc:RequestValidationError):
    # Pydantic errors may otherwise echo supplied tokens, JSON values or
    # malformed provider configuration. Return only field locations/types.
    errors=[{"loc":e["loc"],"type":e["type"],"msg":"Invalid request value"} for e in exc.errors()]
    return JSONResponse(status_code=422,content={"detail":errors},headers={"Cache-Control":"no-store"})


@app.middleware("http")
async def response_security(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="DENY"
    if (request.headers.get("Authorization") or request.headers.get("X-Refresh-Token")
            or request.url.path.startswith(("/api/lab/admin","/api/intelligence/expectations","/api/telegram/admin","/api/broker-data","/api/marginpad","/api/settings","/api/notifications","/api/chat"))):
        response.headers["Cache-Control"]="no-store"
    return response


app.add_middleware(BoundedRequestBody)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(treasury.router, prefix="/api/treasury", tags=["Treasury"])
app.include_router(rates.router, prefix="/api/rates", tags=["Interest Rates"])
app.include_router(news.router, prefix="/api/news", tags=["Economic News"])
app.include_router(dxy.router, prefix="/api/dxy", tags=["DXY"])
app.include_router(market_data.router, prefix="/api/market-data", tags=["Market Data"])
app.include_router(ict.router, prefix="/api/ict", tags=["ICT Analysis"])
app.include_router(research_lab.router, prefix="/api/lab", tags=["Research Lab"])
app.include_router(intelligence.router, prefix="/api/intelligence", tags=["Intelligence Suite"])
app.include_router(ai_decision.router, prefix="/api/ai-decision", tags=["AI Decision"])
app.include_router(macro_analysis.router, prefix="/api/macro-analysis", tags=["Macro Analysis"])
app.include_router(ipda.router, prefix="/api/ipda", tags=["IPDA"])
app.include_router(history.router, prefix="/api/history", tags=["Historical Learning"])
app.include_router(notifications.router, prefix="/api/notifications", tags=["Notifications"])
app.include_router(performance.router, prefix="/api/performance", tags=["Performance"])
app.include_router(settings_router.router, prefix="/api/settings", tags=["Settings"])
app.include_router(top_down.router, prefix="/api/top-down", tags=["Top-Down Analysis"])
app.include_router(marginpad.router, prefix="/api/marginpad", tags=["Private MarginPad research"])
app.include_router(broker_data.router, prefix="/api/broker-data", tags=["Private broker data"])
app.include_router(telegram.router, prefix="/api/telegram", tags=["Telegram alerts"])
app.include_router(chat.router, prefix="/api/chat", tags=["AI Assistant"])


@app.get("/api/health", tags=["Health"])
async def health():
    """Also the endpoint GitHub Actions pings to keep the free Render
    instance warm between scheduled refreshes."""
    return {"status": "ok", "service": "macro-intelligence-ai-backend", "env": settings.environment, "commit": os.environ.get("RENDER_GIT_COMMIT", "")}


@app.get("/api/data-status", tags=["Health"])
async def data_status():
    return await get_data_status()


@app.get("/api/macro-indicators", tags=["Macro Indicators"])
async def macro_indicators():
    return await macro_indicators_service.get_indicators()


@app.post("/api/macro-indicators/refresh", dependencies=[Depends(verify_refresh_token)], tags=["Macro Indicators"])
async def refresh_macro_indicators(series: str | None = None):
    if series is not None and series not in macro_indicators_service.SERIES:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="Unknown macro series")
    return await macro_indicators_service.refresh_indicators(series)
