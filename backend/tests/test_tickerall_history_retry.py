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
    with pytest.raises(feed.FeedError, match="HTTPStatus503"):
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
    with pytest.raises(feed.FeedError, match="HTTPStatus503"):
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
