from fastapi import APIRouter,Depends,Request,Header,HTTPException,BackgroundTasks
import json
from app.deps import verify_admin,verify_refresh_token
from app.services import telegram_alert_service as alerts

router=APIRouter()

@router.post("/refresh",dependencies=[Depends(verify_refresh_token)])
async def refresh():
    return await alerts.refresh_alerts()

@router.get("/admin/status",dependencies=[Depends(verify_admin)])
async def status():
    return await alerts.admin_status()

@router.post("/admin/test",dependencies=[Depends(verify_admin)])
async def test():
    return await alerts.test_delivery()


@router.post("/lifecycle/refresh",dependencies=[Depends(verify_refresh_token)])
async def lifecycle_refresh():
    from app.services.signal_lifecycle_service import refresh_lifecycles
    return await refresh_lifecycles()

@router.get("/admin/lifecycle",dependencies=[Depends(verify_admin)])
async def lifecycle_status():
    from app.services.signal_lifecycle_service import get_lifecycles
    return await get_lifecycles()


@router.post("/reports/refresh",dependencies=[Depends(verify_refresh_token)])
async def reports_refresh():
    from app.services.telegram_management_service import refresh_reports
    return await refresh_reports()

@router.post("/admin/register-webhook",dependencies=[Depends(verify_admin)])
async def register_webhook():
    from app.services.telegram_management_service import register_webhook
    return await register_webhook()

@router.post("/webhook")
async def webhook(request:Request,background:BackgroundTasks,x_telegram_bot_api_secret_token:str=Header(default="")):
    from app.services.telegram_management_service import webhook_allowed,handle_command
    if not webhook_allowed(x_telegram_bot_api_secret_token):raise HTTPException(401,"Unauthorized webhook")
    chunks=[];size=0
    async for chunk in request.stream():
        size+=len(chunk)
        if size>32768:raise HTTPException(413,"Payload too large")
        chunks.append(chunk)
    try:update=json.loads(b"".join(chunks))
    except (ValueError,UnicodeDecodeError):raise HTTPException(400,"Invalid payload") from None
    return await handle_command(update,background)


@router.post("/nasdaq-validation/refresh",dependencies=[Depends(verify_refresh_token)])
async def nasdaq_validation_refresh():
    from app.services import nasdaq_policy_ledger as ledger
    return await ledger.refresh()

@router.get("/admin/nasdaq-validation",dependencies=[Depends(verify_admin)])
async def nasdaq_validation_status():
    import asyncio
    from app.services import nasdaq_policy_ledger as ledger
    return await asyncio.to_thread(ledger.report)

@router.get("/admin/assistant-status",dependencies=[Depends(verify_admin)])
async def assistant_status():
    from app.services.telegram_management_service import connection_check
    return await connection_check()

@router.post("/assistant-connection/refresh",dependencies=[Depends(verify_refresh_token)])
async def assistant_connection():
    from app.services.telegram_management_service import connection_check
    return await connection_check(register_missing=True)

@router.post("/personal/refresh",dependencies=[Depends(verify_refresh_token)])
async def personal_refresh():
    from app.services.telegram_research_commands import refresh_personal
    return await refresh_personal()
