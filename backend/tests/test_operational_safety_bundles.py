from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services import tickerall_service as feed,broker_session_calendar as calendar
from app.services import gold_broker_paper as paper,gold_signal_validation as validation,cme_positioning as cme

T=datetime(2026,1,5,16,tzinfo=timezone.utc)

def stats(pid,win=True,at=T):
    v=validation.empty(pid)
    v.update(outcomes=100,target_wins=100 if win else 70,net_r=100. if win else 5.,
             days=[str(i) for i in range(20)],
             recent=[{"win":int(win),"unknown":0,"net_r":1. if win else -1.,"closed_at":at.isoformat()} for _ in range(30)])
    return v

def test_rollback_restores_only_fresh_independently_validated_policy(monkeypatch):
    old=stats("prior:incumbent")
    current=stats("current:incumbent",False)
    state={"active":None,"validation":current,"retired_validation_policies":["prior:incumbent"]}
    paper.archive_validated_policy(state,old,T)
    monkeypatch.setattr(validation,"selected_policy",lambda s:("prior:incumbent",object(),None))
    restored=paper.rollback_candidate(state,T)
    assert restored["validation"]==old and restored["rollback"]["state"]=="restored_paused"
    assert restored["retired_validation_policies"]==["current:incumbent"]
    assert state["validation"]==current
    assert paper.rollback_candidate({**state,"active":{"id":"open"}},T) is None
    assert paper.rollback_candidate(state,T+timedelta(days=15)) is None
    monkeypatch.setattr(validation,"selected_policy",lambda s:None)
    assert paper.rollback_candidate(state,T) is None

def test_drawdown_guard_rejects_despite_high_target_rate():
    s=stats("p:incumbent")
    for i in range(3):
        s["recent"][i].update(win=0,net_r=-4.)
    s["target_wins"]=97
    report=validation.evidence(s,T)
    assert report["recent_win_rate"]==.9 and report["recent_drawdown_r"]==12
    assert not report["alert_eligible"]

@pytest.mark.asyncio
async def test_no_reconnect_on_verified_closure(monkeypatch):
    s=SimpleNamespace(tickerall_auto_reconnect_enabled=True,tickerall_demo_investor_password="fixture",tickerall_gold_symbol="GOLD")
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(feed,"symbols",lambda:["GOLD"])
    monkeypatch.setattr(feed,"RECOVERY",{"state":"idle","next_attempt":0.,"failures":0})
    monkeypatch.setattr(feed,"GET_COOLDOWN",{"until":0.})
    monkeypatch.setattr(feed,"cached_cold_roster",AsyncMock(return_value={"hot":False}))
    monkeypatch.setattr(calendar,"status",lambda *args:{"state":"reviewed_closed"})
    with pytest.raises(feed.FeedError,match="BrokerMarketClosed"):
        await feed.recover()
    assert feed.RECOVERY["state"]=="reviewed_closed"

@pytest.mark.asyncio
async def test_startup_recovery_single_bounded_task(monkeypatch):
    import asyncio
    s=SimpleNamespace(tickerall_auto_reconnect_enabled=True,tickerall_demo_investor_password="fixture",tickerall_history_enabled=True,tickerall_stream_enabled=False,tickerall_live_research_enabled=False)
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(feed,"configured",lambda:True)
    monkeypatch.setattr(feed,"STARTUP_TASK",None)
    fn=AsyncMock(return_value={"hot":True})
    monkeypatch.setattr(feed,"account",fn)
    feed.start_recovery()
    first=feed.STARTUP_TASK
    feed.start_recovery()
    assert feed.STARTUP_TASK is first
    await first
    fn.assert_awaited_once()
    await feed.stop_recovery()
    s.tickerall_stream_enabled=True
    feed.start_recovery()
    assert feed.STARTUP_TASK is None

def test_cftc_separates_nq_and_mnq_and_rejects_identity():
    base={"market_and_exchange_names":"NASDAQ MINI - CHICAGO MERCANTILE EXCHANGE","report_date_as_yyyy_mm_dd":"2026-01-01T00:00:00","open_interest_all":"1000","noncomm_positions_long_all":"500","noncomm_positions_short_all":"400"}
    nq={**base,"cftc_contract_market_code":"209742"}
    mnq={**base,"cftc_contract_market_code":"209747","open_interest_all":"2000"}
    prior={**nq,"report_date_as_yyyy_mm_dd":"2025-12-25T00:00:00","open_interest_all":"900"}
    r=cme.normalize([nq,mnq,prior],T.date())
    assert r["contracts"]["NQ"]["weekly_open_interest_change"]==100
    assert r["contracts"]["MNQ"]["latest"]["open_interest_contracts"]==2000
    assert not r["live"] and not r["training_eligible"]
    with pytest.raises(ValueError,match="ContractMismatch"):cme.normalize([{**nq,"cftc_contract_market_code":"20974+"}],T.date())
    with pytest.raises(ValueError,match="FutureCFTCReport"):cme.normalize([{**nq,"report_date_as_yyyy_mm_dd":"2026-02-01"}],T.date())

def test_cme_endpoint_private_and_no_store():
    from fastapi.testclient import TestClient
    from app.main import app
    response=TestClient(app).get("/api/marginpad/admin/cme-positioning")
    assert response.status_code==401
    assert response.headers["cache-control"]=="no-store"


def test_gold_adaptive_risk_only_reduces_and_halts():
    assert paper.risk_fraction({"equity":10000,"peak_equity":10000},{})==paper.RISK
    assert paper.risk_fraction({"equity":9500,"peak_equity":10000},{"entry_regime":"aligned_volatile"})==paper.RISK*.25
    assert paper.risk_fraction({"equity":9000,"peak_equity":10000},{})==0.


@pytest.mark.asyncio
async def test_reconnect_cannot_mutate_during_provider_read_cooldown(monkeypatch):
    import time
    s=SimpleNamespace(tickerall_auto_reconnect_enabled=True,tickerall_demo_investor_password="fixture")
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(feed,"RECOVERY",{"state":"idle","next_attempt":0.,"failures":0})
    monkeypatch.setattr(feed,"GET_COOLDOWN",{"until":time.monotonic()+900})
    monkeypatch.setattr(feed,"cached_cold_roster",AsyncMock(return_value={"hot":False}))
    def no_client(*args,**kwargs):raise AssertionError("Cooldown must prevent a provider POST")
    monkeypatch.setattr(feed.httpx,"AsyncClient",no_client)
    with pytest.raises(feed.FeedError,match="ProviderRateCooldown"):
        await feed.recover()
    assert feed.retry_delay(2)>800
