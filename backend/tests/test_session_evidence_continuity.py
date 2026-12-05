from datetime import datetime,timedelta,timezone
from unittest.mock import AsyncMock
import pytest
from app.services import provider_continuity as continuity,broker_session_calendar as calendar,tickerall_service as feed

T=datetime(2026,1,5,16,tzinfo=timezone.utc)

def test_untimestamped_rest_reference_cannot_be_used_as_fresh_tick():
    p=continuity.rest_reference("GOLD",{"symbol":"GOLD","bid":2100,"ask":2101},T)
    assert p["state"]=="untimestamped_reference" and p["tick_at"] is None
    assert not p["fresh"] and not p["executable"] and p["display_only"]
    assert "timestamp" not in p
    assert continuity.rest_reference("GOLD",{"symbol":"GOLD","bid":None,"ask":None},T)["state"]=="not_quoted"
    for bad in ({"symbol":"OTHER","bid":2100,"ask":2101},{"symbol":"GOLD","bid":2101,"ask":2100},{"symbol":"GOLD","bid":None,"ask":2101}):
        with pytest.raises(feed.FeedError):continuity.rest_reference("GOLD",bad,T)

@pytest.mark.asyncio
async def test_rest_backup_never_reconnects_or_substitutes_symbols(monkeypatch):
    monkeypatch.setattr(feed,"configured",lambda:True)
    monkeypatch.setattr(feed,"symbols",lambda:["GOLD"])
    account=AsyncMock(return_value={"hot":False})
    get=AsyncMock()
    monkeypatch.setattr(feed,"account",account);monkeypatch.setattr(feed,"get",get)
    with pytest.raises(feed.FeedError,match="SymbolNotConfigured"):await continuity.gold_rest("OTHER")
    with pytest.raises(feed.FeedError,match="BrokerSessionCold"):await continuity.gold_rest("GOLD")
    account.assert_awaited_once_with(require_hot=False)
    get.assert_not_awaited()

def test_observed_closure_expires_and_conflict_is_not_future_schedule():
    quote={"state":"market_closed","diagnostic":"MarketClosed","checked_at":T.isoformat()}
    review={"state":"reviewed_open"}
    state=calendar.observed_status(review,quote,"marginpad",T)
    assert state["conflict"] and state["observed_state"]=="provider_reported_closed" and not state["future_schedule_verified"]
    assert calendar.observed_status(review,quote,"marginpad",T+timedelta(seconds=181))["observed_state"]=="unknown"
    assert calendar.observed_status(review,{"state":"unavailable"},"marginpad",T)["observed_state"]=="unknown"
    tick={"fresh":True,"timestamp":T.isoformat()}
    assert calendar.observed_status({"state":"reviewed_closed"},tick,"tickerall",T)["conflict"]
    assert calendar.observed_status(review,{"fresh":False,"received_at":T.isoformat()},"tickerall",T)["observed_state"]=="unknown"

def test_calendar_review_input_does_not_mutate_config(monkeypatch):
    import json
    from types import SimpleNamespace
    monkeypatch.setattr(calendar,"get_settings",lambda:SimpleNamespace(tickerall_session_calendar_json=""))
    doc=json.dumps({"provider":"tickerall","source":"fixture","reviewed_from":T.isoformat(),"reviewed_until":(T+timedelta(hours=6)).isoformat(),"symbols":{"GOLD":[[T.isoformat(),(T+timedelta(hours=4)).isoformat()]]}})
    assert calendar.status("GOLD",T,raw=doc)["state"]=="reviewed_open"
    assert calendar.status("GOLD",T)["state"]=="unknown"

def test_calendar_review_is_private():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/api/broker-data/admin/calendar-review",json={"provider":"tickerall","symbol":"GOLD","document":"{}"}).status_code==401
