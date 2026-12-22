"""Retry only idempotent candle reads, keeping history outages visible."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call
from datetime import datetime, timezone
import httpx
import pytest

from app.services import tickerall_service as feed, gold_broker_runtime as runtime


@pytest.fixture
def history(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(feed, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(feed, "HISTORY_UNTIL", 0.)
    monkeypatch.setattr(feed, "HISTORY_LAST_ERROR", None)
    monkeypatch.setattr(feed, "GET_COOLDOWN", {"until": 0.})
    monkeypatch.setattr(feed, "configured", lambda: True)
    monkeypatch.setattr(feed, "get_settings", lambda: SimpleNamespace(tickerall_api_key="test"))
    async def advance(delay):
        clock[0] += delay
    sleep = AsyncMock(side_effect=advance)
    monkeypatch.setattr(feed, "asyncio", SimpleNamespace(sleep=sleep))
    client = MagicMock()
    client.return_value.__aenter__.return_value = client.return_value
    client.return_value.get = AsyncMock()
    monkeypatch.setattr(feed.httpx, "AsyncClient", client)
    return client, client.return_value.get, sleep


def unavailable(delay="5"):
    return httpx.Response(503, headers={"Retry-After": delay}, json={"error": "HISTORY_UNAVAILABLE"})


async def test_read_retries_same_window_after_provider_wait(history):
    client, get, sleep = history
    get.side_effect = [unavailable("7"), httpx.Response(200, json={"count": 1})]
    assert await feed.get("/v1/accounts/demo/candles", {"timeframe": "M5"}) == {"count": 1}
    assert sleep.await_args_list == [call(7)]
    assert get.await_count == 2 and get.await_args_list[0] == get.await_args_list[1]
    assert [c.kwargs["timeout"].read for c in client.call_args_list] == [115, 30]
    assert feed.history_remaining() == 0


async def test_persistent_history_failure_stays_failed_and_does_not_stop_quotes(history):
    _, get, sleep = history
    get.side_effect = [unavailable(), unavailable("45"), httpx.Response(200, json={"fresh": True})]
    with pytest.raises(feed.FeedError, match="HistoryUnavailable503"):
        await feed.get("/demo/candles")
    assert sleep.await_args_list == [call(5)]
    assert feed.history_remaining() == 45
    with pytest.raises(feed.FeedError, match="HistoryRetryPending"):
        await feed.get("/demo/candles")
    assert await feed.get("/demo/quote") == {"fresh": True}
    assert get.await_count == 3


async def test_long_backoff_returns_without_sleep_or_account_mutation(history):
    client, get, sleep = history
    get.return_value = unavailable("90")
    with pytest.raises(feed.FeedError, match="HistoryUnavailable503"):
        await feed.get("/demo/candles")
    assert get.await_count == 1 and feed.history_remaining() == 90
    sleep.assert_not_awaited()
    client.return_value.post.assert_not_called()


@pytest.mark.parametrize("status", [401, 403, 429])
async def test_no_retry_for_auth_or_rate_limit(history, status):
    _, get, sleep = history
    get.return_value = httpx.Response(status, json={})
    with pytest.raises(feed.FeedError, match=f"HTTPStatus{status}"):
        await feed.get("/demo/candles")
    assert get.await_count == 1
    sleep.assert_not_awaited()


def test_retry_date_and_invalid_header(monkeypatch):
    monkeypatch.setattr(feed, "now", lambda: datetime(2026, 12, 21, 9, tzinfo=timezone.utc))
    assert feed.history_wait(unavailable("Mon, 21 Dec 2026 09:00:09 GMT")) == 9
    assert feed.history_wait(unavailable("invalid")) == 5
    assert runtime.failure_code(feed.FeedError("HTTPStatus503")) == "service_unavailable"
    assert runtime.failure_code(feed.FeedError("HistoryRetryPending")) == "history_retry_pending"


AT = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
PARAMS = {"symbol": "GOLD", "timeframe": "M5", "from": "2026-12-21T08:00:00Z",
          "to": "2026-12-21T08:59:59Z"}


def payload(minutes):
    rows = [{"timestamp": int(AT.timestamp()) - i*60, "open": 100, "close": 101,
             "high": 102, "low": 99} for i in minutes]
    return {"symbol": "GOLD", "timeframe": "M5", "count": len(rows), "candles": rows,
            "coverage": "complete", "truncated": False}


async def test_lookback_limits_same_instrument_response_to_original_window(history, monkeypatch):
    monkeypatch.setattr(feed, "now", lambda: AT)
    _, get, _ = history
    get.side_effect = [unavailable(), httpx.Response(200, json=payload([65, 60, 5, 0]))]
    result = await feed.get("/demo/candles", PARAMS)
    assert get.await_args_list[0].kwargs["params"] == PARAMS
    assert get.await_args_list[1].kwargs["params"] == {"symbol": "GOLD", "timeframe": "M5", "hours": 2}
    assert result == payload([60, 5])


def test_reject_incomplete_empty_or_wrong_history():
    retry = feed.lookback_retry(PARAMS, AT)
    for bad in (payload([65]), payload([]), {**payload([5]), "symbol": "OTHER"},
                {**payload([5]), "coverage": "partial"}, {**payload([5]), "truncated": True}):
        with pytest.raises(feed.FeedError):
            feed.trim_lookback(bad, PARAMS, retry, AT)
    assert feed.lookback_retry({**PARAMS, "to": "2026-12-21T08:30:00Z"}, AT) is None
    assert feed.lookback_retry({**PARAMS, "timeframe": "D1"}, AT) is None
    assert feed.history_failure(httpx.Response(503, json={"error": "private"})) == "HTTPStatus503"

async def test_busy_history_reason_survives_cooldown_and_quotes(history):
    _, get, sleep = history
    get.side_effect = [
        httpx.Response(503, headers={"Retry-After":"30"}, json={"error":"HISTORY_BUSY"}),
        httpx.Response(200, json={"fresh":True}),
    ]
    with pytest.raises(feed.FeedError, match="HistoryBusy503"):
        await feed.get("/demo/candles")
    with pytest.raises(feed.FeedError, match="HistoryRetryPending"):
        await feed.get("/demo/candles")
    assert feed.HISTORY_LAST_ERROR == "HistoryBusy503"
    assert await feed.get("/demo/quote") == {"fresh":True}
    assert feed.HISTORY_LAST_ERROR == "HistoryBusy503"
    assert get.await_count == 2
    sleep.assert_not_awaited()


async def test_gateway_timeout_obeys_history_retry_after(history):
    _, get, sleep = history
    get.return_value = httpx.Response(504, headers={"Retry-After":"25"})
    with pytest.raises(feed.FeedError, match="HistoryTimeout504"):
        await feed.get("/demo/candles")
    assert feed.HISTORY_LAST_ERROR == "HistoryTimeout504"
    assert feed.history_remaining() == 25
    sleep.assert_not_awaited()
