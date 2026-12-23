from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.services import broker_session_calendar, gold_broker_runtime as runtime
from app.services import gold_continuity as continuity, tickerall_service as feed

AT = datetime(2026, 12, 23, 10, 1, tzinfo=timezone.utc)


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setattr(feed, "now", lambda: AT)
    monkeypatch.setattr(feed, "get_settings", lambda: SimpleNamespace(tickerall_history_enabled=True))
    monkeypatch.setattr(feed, "verify_symbol", AsyncMock())
    monkeypatch.setattr(feed, "read_retry_remaining", lambda: 0)
    monkeypatch.setattr(feed, "history_remaining", lambda: 0)
    monkeypatch.setattr(feed, "retry_remaining", lambda: 0)
    monkeypatch.setattr(continuity.native, "symbol", lambda: "GOLD")
    monkeypatch.setattr(continuity.native, "read", lambda *_: [{"datetime": feed.iso(AT-timedelta(days=5))}])
    monkeypatch.setattr(broker_session_calendar, "status", lambda *_: {"state":"unknown"})
    monkeypatch.setattr(feed, "store", Mock())
    monkeypatch.setattr(feed, "request_window", AsyncMock())
    return feed.request_window


@pytest.mark.parametrize("slot,frame", [(0,"M5"), (1,"M15"), (3,"H1"), (7,"H4")])
async def test_stalled_edge_uses_six_native_intervals(native, slot, frame):
    duration = timedelta(seconds=feed.FRAMES[frame])
    rows = [{"bar_start": feed.iso(AT-duration-timedelta(minutes=1))}]
    native.return_value = rows, {"coverage":"complete","truncated":False,"count":1}
    result = await continuity.repair_once(slot)
    assert result["state"] == "tail_updated" and result["timeframe"] == frame
    native.assert_awaited_once_with("GOLD", frame, AT-6*duration, AT)
    feed.store.assert_called_once_with("GOLD", frame, rows)


async def test_repair_waits_for_history_and_session(native, monkeypatch):
    monkeypatch.setattr(feed, "history_remaining", lambda: 30)
    assert (await continuity.repair_once(0))["state"] == "backoff"
    monkeypatch.setattr(feed, "history_remaining", lambda: 0)
    monkeypatch.setattr(broker_session_calendar, "status", lambda *_: {"state":"reviewed_closed"})
    assert (await continuity.repair_once(0))["state"] == "session_unavailable"
    native.assert_not_awaited()


async def test_503_does_not_trigger_stacked_retries_or_synthetic_writes(native):
    native.side_effect = feed.FeedError("HistoryUnavailable503")
    with pytest.raises(runtime.RefreshFailure, match="M5_service_unavailable"):
        await runtime.refresh_prices()
    assert native.await_count == 1
    assert await continuity.repair_once(0) == {
        "state":"tail_pending", "issue":"HistoryUnavailable503", "timeframe":"M5"}
    feed.store.assert_not_called()


async def test_failed_backfill_reduces_window_and_retains_cursor(native, monkeypatch):
    row = {"cursor_at":feed.iso(AT), "target_start":feed.iso(AT-timedelta(days=30)),
           "last_result":{"window_days":2,"coverage":"partial"}}
    monkeypatch.setattr(feed, "claim", lambda *_: row)
    monkeypatch.setattr(feed, "finish", lambda current, values: current.update(values))
    native.side_effect = feed.FeedError("HistoryUnavailable503")
    for days in (1, .5, .25):
        assert (await feed.backfill("GOLD", "M15"))["state"] == "failed"
        assert row["cursor_at"] == feed.iso(AT)
        assert native.await_args.args[2:] == (AT-timedelta(days=days), AT)
    feed.store.assert_not_called()
