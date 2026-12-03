import asyncio
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import cache
from app.request_limits import BoundedRequestBody,MAX_BODY

def test_large_body_and_validation_redaction():
    client=TestClient(app)
    r=client.post("/api/chat/message",content=b"x"*(MAX_BODY+1))
    assert r.status_code==413 and r.headers["cache-control"]=="no-store"
    r=client.post("/api/chat/message",json={"messages":[{"role":"secret-fixture-should-not-echo","content":"x"}]})
    assert r.status_code==422 and "secret-fixture-should-not-echo" not in r.text

@pytest.mark.asyncio
async def test_chunked_body_limit_without_content_length():
    called=[];sent=[]
    async def downstream(scope,receive,send):called.append(True)
    messages=iter([{"type":"http.request","body":b"x"*MAX_BODY,"more_body":True},{"type":"http.request","body":b"x","more_body":False}])
    async def receive():return next(messages)
    async def send(msg):sent.append(msg)
    await BoundedRequestBody(downstream)({"type":"http","method":"POST","path":"/api/chat/message","headers":[]},receive,send)
    assert not called and sent[0]["status"]==413

@pytest.mark.asyncio
async def test_cache_same_key_coalesced_and_invalidation_safe():
    cache.clear_cache();calls=[];started=asyncio.Event();release=asyncio.Event()
    @cache.ttl_cache(30)
    async def fetch():
        calls.append(len(calls)+1);value=calls[-1]
        if value==1:started.set();await release.wait()
        return value
    a=asyncio.create_task(fetch());await started.wait()
    b=asyncio.create_task(fetch());await asyncio.sleep(0)
    assert len(calls)==1
    cache.clear_cache()
    assert await fetch()==2
    release.set()
    assert await a==1 and await b==1
    assert await fetch()==2
    cache.clear_cache()

@pytest.mark.asyncio
async def test_cache_failure_is_not_cached():
    cache.clear_cache();calls=[]
    @cache.ttl_cache(30)
    async def fetch():
        calls.append(1)
        if len(calls)==1:raise RuntimeError("test")
        return 2
    with pytest.raises(RuntimeError):await fetch()
    assert await fetch()==2
    cache.clear_cache()

@pytest.mark.asyncio
async def test_nasdaq_alert_withheld_before_provider_and_database_reads(monkeypatch):
    from app.services import telegram_alert_service as alerts
    from unittest.mock import AsyncMock
    monkeypatch.setattr(alerts,"configuration",lambda:(True,"123456:"+"a"*35,"-1001234567890"))
    monkeypatch.setattr(alerts,"get_supabase",lambda:None)
    desk=AsyncMock(side_effect=AssertionError("do not request unqualified asset"))
    send=AsyncMock(side_effect=AssertionError("must not send"))
    monkeypatch.setattr(alerts,"get_desk",desk)
    monkeypatch.setattr(alerts,"deliver",send)
    r=await alerts.refresh_alerts(asset_filter=["NQ"])
    assert r["sent"]==0 and r["skipped"]["NQ"]=="outbound_withheld_exact_policy_validation_required"
    desk.assert_not_awaited();send.assert_not_awaited()


def test_shared_portfolio_exposure_separates_pending_and_open():
    from app.services.paper_portfolio_service import summarize_portfolio
    rows=[{"asset":"XAUUSD","direction":"long","status":"open","notional_usd":500},
          {"asset":"NQ","direction":"short","status":"pending","notional_usd":500},
          {"asset":"XAUUSD","direction":"long","status":"closed","net_pnl_usd":100}]
    r=summarize_portfolio(iter(rows))
    assert r["realized_equity"]==10100 and r["reserved_notional"]==1000
    assert r["exposure"]["by_asset"][0]["open_notional"]==500
    assert r["exposure"]["by_asset"][1]["pending_notional"]==500
    assert r["exposure"]["by_asset"][1]["short_notional"]==500
    assert r["exposure"]["unreserved_realized_equity"]==9100
