from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import json
import pytest
from app.services import tickerall_service as feed,marginpad_service as mp,broker_session_calendar as calendar,provider_continuity as continuity

T=datetime(2026,1,5,16,tzinfo=timezone.utc)

@pytest.mark.asyncio
async def test_reconnect_root_survives_cooldown_and_manual_recovery(monkeypatch):
    s=SimpleNamespace(tickerall_account_id="demo",tickerall_auto_reconnect_enabled=True,tickerall_demo_investor_password="fixture-password",tickerall_api_key="fixture-key")
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(feed,"RECOVERY",{"state":"idle","next_attempt":0.,"failures":0})
    monkeypatch.setattr(feed,"GET_COOLDOWN",{"until":0.})
    monkeypatch.setattr(feed,"ROSTER_CACHE",{"account":None,"checked":-1e9})
    cold={"id":"demo","broker":"mt5","isDemo":True,"hot":False}
    roster=AsyncMock(return_value=cold)
    monkeypatch.setattr(feed,"roster_account",roster)
    post=AsyncMock(return_value=SimpleNamespace(status_code=503,content=b"{}",json=lambda:{"error":"BROKER_UNREACHABLE"}))
    class Client:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,*a,**k):return await post(*a,**k)
    monkeypatch.setattr(feed.httpx,"AsyncClient",Client)
    with pytest.raises(feed.FeedError,match="BrokerReconnectUnreachable"):await feed.account()
    before=roster.await_count
    with pytest.raises(feed.FeedError,match="BrokerReconnectCooldown"):await feed.account()
    assert roster.await_count==before
    post.assert_awaited_once()
    state=feed.recovery_status()
    assert state["last_error"]=="BrokerReconnectUnreachable" and state["failures"]==1 and state["retry_after_seconds"]>0
    assert "fixture-password" not in str(state) and "fixture-key" not in str(state)
    feed.ROSTER_CACHE["checked"]=-1e9
    roster.return_value={**cold,"hot":True}
    assert (await feed.account())["hot"]
    assert feed.recovery_status()["last_error"] is None and feed.retry_remaining()==0
    post.assert_awaited_once()

def test_reconnect_distinguishes_auth_rate_and_endpoint():
    def resp(status,code):return SimpleNamespace(status_code=status,content=b"{}",json=lambda:{"error":code},headers={"Retry-After":"300"})
    assert feed.reconnect_error(resp(401,"BROKER_AUTH_FAILED"))=="BrokerReconnectCredentialRejected"
    assert feed.reconnect_error(resp(401,"UNAUTHORIZED"))=="BrokerReconnectAccessRejected"
    assert feed.reconnect_error(resp(404,"OTHER"))=="BrokerReconnectEndpointUnavailable"
    assert feed.reconnect_error(resp(429,"RATE_LIMIT"))=="BrokerReconnectRateLimited"
    assert feed.retry_after(resp(429,"RATE_LIMIT"))==300

@pytest.mark.asyncio
async def test_marginpad_429_blocks_followup_without_network(monkeypatch):
    monkeypatch.setattr(mp,"COOLDOWN",{"until":0.,"diagnostic":None})
    monkeypatch.setattr(mp,"HITS",mp.deque())
    monkeypatch.setattr(mp,"get_settings",lambda:SimpleNamespace(marginpad_requests_per_minute=12,marginpad_api_key=""))
    calls=[]
    class Response:
        status_code=429
        headers={"Retry-After":"180"}
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
    class Client:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        def stream(self,*a,**k):
            calls.append(a)
            return Response()
    monkeypatch.setattr(mp.httpx,"AsyncClient",Client)
    with pytest.raises(mp.MarginError,match="HTTPStatus429"):await mp.get("/api/bot/v1/klines")
    with pytest.raises(mp.MarginError,match="ProviderRateCooldown"):await mp.get("/api/bot/v1/price")
    assert len(calls)==1 and mp.retry_remaining()>0

def test_calendar_requires_explicit_review_range_and_separates_providers(monkeypatch):
    start=T-timedelta(hours=2);end=T+timedelta(hours=4)
    obj={"provider":"tickerall","source":"fixture broker calendar","reviewed_from":start.isoformat(),"reviewed_until":end.isoformat(),"symbols":{"GOLD":[[start.isoformat(),(T-timedelta(hours=1)).isoformat()],[(T+timedelta(hours=1)).isoformat(),end.isoformat()]]}}
    s=SimpleNamespace(tickerall_session_calendar_json=json.dumps(obj),marginpad_session_calendar_json=json.dumps(obj))
    monkeypatch.setattr(calendar,"get_settings",lambda:s)
    assert calendar.status("GOLD",T)["state"]=="reviewed_closed"
    assert calendar.status("GOLD",T,"marginpad")["state"]=="review_required"
    assert calendar.status("GOLD",T+timedelta(hours=2))["state"]=="reviewed_open"
    obj.pop("reviewed_from");s.tickerall_session_calendar_json=json.dumps(obj)
    assert calendar.status("GOLD",T)["state"]=="unknown"
    assert calendar.status("GOLD",end)["state"]=="review_required"
    s.tickerall_session_calendar_json=""
    assert calendar.status("GOLD",T)["state"]=="unknown"

def test_calendar_repairs_only_short_gaps_within_exact_session():
    bars=[{"datetime":(T+timedelta(minutes=i)).isoformat()} for i in (0,15,45,90)]
    intervals=[(T,T+timedelta(minutes=60)),(T+timedelta(minutes=90),T+timedelta(hours=2))]
    assert calendar.repair_gaps(bars,900,T+timedelta(hours=3),intervals)==[(T+timedelta(minutes=30),T+timedelta(minutes=30))]

def test_historical_continuity_never_claims_live_or_future_reference():
    bars=[{"datetime":T.isoformat(),"close":2100.}]
    assert continuity.historical_reference(bars,900,T) is None
    ref=continuity.historical_reference(bars,900,T+timedelta(minutes=30))
    assert ref["age_seconds"]==900 and not ref["live"] and not ref["executable"]
    status=continuity.report("tickerall","GOLD",ref)
    assert status["live_failover"]=="blocked_no_verified_equivalent_feed"
    assert not status["can_substitute_for_live_quote"] and not status["can_mix_training_datasets"]


def test_documented_session_recovery_requires_matching_demo_identity(monkeypatch):
    s=SimpleNamespace(tickerall_account_id="demo",tickerall_demo_login="12345678",tickerall_demo_server="Fixture-Demo",tickerall_demo_investor_password="fixture-password")
    account={"server":"Fixture-Demo","accountNumber":"****5678"}
    endpoint,payload=feed.reconnect_request(s,account)
    assert endpoint=="/v1/sessions" and payload["account"]=="12345678" and payload["broker"]=="mt5"
    feed.confirm_session_response(SimpleNamespace(json=lambda:{"accountId":"demo","isDemo":True}),s,endpoint)
    with pytest.raises(feed.FeedError,match="IdentityConfiguration"):
        feed.confirm_session_response(SimpleNamespace(json=lambda:{"accountId":"other","isDemo":True}),s,endpoint)
    with pytest.raises(feed.FeedError,match="IdentityConfiguration"):
        feed.reconnect_request(s,{**account,"accountNumber":"****0000"})

def test_not_ready_is_transient_not_bad_password():
    response=SimpleNamespace(status_code=401,content=b"{}",headers={"Retry-After":"120"},json=lambda:{"error":"BROKER_AUTH_FAILED","details":{"reason":"ACCOUNT_NOT_READY","credentialRejected":False,"retryAfterSeconds":180}})
    assert feed.reconnect_error(response)=="BrokerReconnectAccountNotReady"
    assert feed.retry_after(response)==180

def test_quality_audit_never_invents_verified_feed(monkeypatch):
    monkeypatch.setattr(calendar,"get_settings",lambda:SimpleNamespace(tickerall_session_calendar_json=""))
    bars=[{"datetime":(T+timedelta(minutes=i)).isoformat(),"open":2,"high":3,"low":1,"close":2} for i in (0,15,45,45,90)]
    report=continuity.quality_report("tickerall","GOLD",bars,900,T+timedelta(minutes=60))
    assert report["valid_completed_bars"]==3 and report["duplicate_timestamps"]==1 and report["invalid_bars"]==1
    assert report["observed_gaps"]==1 and report["confirmed_session_gaps"]==0
    assert not report["independent_feed_verified"] and not report["can_mix_training_datasets"]
