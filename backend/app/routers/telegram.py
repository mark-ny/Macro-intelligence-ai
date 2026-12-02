from fastapi import APIRouter,Depends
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
