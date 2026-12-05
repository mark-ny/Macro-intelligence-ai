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


@pytest.mark.asyncio
async def test_operator_check_and_recovery_use_distinct_account_paths(monkeypatch):
    from app.routers import broker_data
    monkeypatch.setattr(feed,"configured",lambda:True)
    monkeypatch.setattr(feed,"recovery_status",lambda:{"state":"connected"})
    account=AsyncMock(return_value={"hot":True,"demo":True,"broker":"mt5"})
    monkeypatch.setattr(feed,"account",account)
    assert (await broker_data.connection_check())["state"]=="connected"
    account.assert_awaited_once_with(require_hot=False)
    account.reset_mock()
    assert (await broker_data.reconnect())["state"]=="connected"
    account.assert_awaited_once_with()

def test_operator_controls_require_admin():
    from fastapi.testclient import TestClient
    from app.main import app
    client=TestClient(app)
    assert client.get("/api/broker-data/admin/connection-check").status_code==401
    assert client.post("/api/broker-data/admin/reconnect").status_code==401
    assert client.get("/api/broker-data/admin/provider-quality").status_code==401

def test_gold_evidence_freshness_fails_closed():
    from app.services import gold_signal_validation as v
    s=v.empty("fixture:incumbent")
    s.update(outcomes=100,target_wins=100,net_r=100.,days=[str(i) for i in range(20)],
             recent=[{"win":1,"unknown":0,"net_r":1.,"closed_at":T.isoformat()} for _ in range(30)])
    assert v.evidence(s,T)["alert_eligible"]
    assert not v.evidence(s,T+timedelta(days=15))["alert_eligible"]
    assert not v.evidence(s,T-timedelta(seconds=1))["alert_eligible"]
    assert v.evidence(s,T+timedelta(days=15))["drift_state"]=="stale_evidence"


def test_gold_selection_rejects_tampered_weights(monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from app.services import gold_signal_validation as v
    from app.services.continuous_learning_service import digest
    from app.services.intraday_learning_service import SHAPE
    weights=np.ones(SHAPE).tolist()
    row={"id":"fixture","artifact":{"q":weights},"forward":{"status":"review_required"},
         "historical":{"learning_audit":{"incumbent_weight_hash":digest(weights)}}}
    class Query:
        def eq(self,*args):return self
        def limit(self,*args):return self
        def execute(self):return SimpleNamespace(data=[row])
    monkeypatch.setattr(v.learning,"cohorts",lambda *args:Query())
    assert v.selected_policy({})[0]=="fixture:incumbent"
    row["artifact"]["q"]=np.zeros(SHAPE).tolist()
    assert v.selected_policy({}) is None


def test_independent_daily_reference_cannot_be_live_or_training_substitute():
    data=[{"date":"2026-01-05","close":2200},{"date":"2026-01-04","close":2100},{"date":"2026-01-03","close":float("nan")}]
    result=continuity.daily_spot_reference(data,T)
    assert result["date"]=="2026-01-04" and result["close"]==2100
    assert not result["live"] and not result["executable"] and not result["can_mix_training_datasets"]
    assert continuity.daily_spot_reference(data,T+timedelta(days=20))["state"]=="stale_reference"
