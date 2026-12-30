from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.routers import broker_data
from app.services import terminal_service as terminal
from app.services.advanced_ict_service import session_windows


NOW = datetime(2026, 12, 30, 16, 10, tzinfo=timezone.utc)


def row(time):
    return {"bar_start": "2026-12-30T" + time + ":00Z", "open": 2, "high": 3, "low": 1, "close": 2}


def test_session_explanations_preserve_strict_coverage():
    bars = [dict(row(t), datetime=row(t)["bar_start"]) for t in ("14:30", "14:45")]
    def windows(asset, now=NOW):
        return {s["name"]: s for s in session_windows(bars, now, asset)[:4]}
    qqq = windows("NQ")
    assert qqq["asia"]["coverage"] == "upcoming"
    assert qqq["london"]["coverage"] == "outside_regular_QQQ_hours"
    assert qqq["new_york"]["coverage"] == "partial_QQQ_hours"
    assert qqq["cash_open"]["coverage"] == "partial"
    assert all(s["state"] == "incomplete" and "high" not in s for s in qqq.values())
    assert windows("XAUUSD")["london"]["coverage"] == "no_bars"
    assert windows("NQ", NOW.replace(hour=15))["cash_open"]["coverage"] == "in_progress"


def test_bad_interval_does_not_erase_independent_data(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(terminal, "get_supabase", lambda: db)
    query = db.table.return_value.select.return_value.eq.return_value.order.return_value.limit.return_value
    query.execute.side_effect = [OSError(), SimpleNamespace(data=[row("16:10"),row("16:05")]),
                                 SimpleNamespace(data=[dict(row("15:45"), low=99)])]
    assert terminal.read_intraday("NQ", 15, NOW) == ([], [])
    assert len(terminal.read_intraday("NQ", 5, NOW)[1]) == 1
    assert terminal.read_intraday("NQ", 15, NOW) == ([], [])


async def test_watchlist_stream_scoped_to_configured_gold(monkeypatch):
    monkeypatch.setattr(broker_data, "get_settings", lambda: SimpleNamespace(tickerall_gold_symbol="GOLD.m"))
    quote = {"bid": 100, "timestamp": NOW.isoformat(), "fresh": True}
    snapshot = {"quotes": {"GOLD.m": dict(quote, ask=110), "OTHER": {"bid": 200}}, "forming": {}}
    monkeypatch.setattr(broker_data.stream, "snapshot", lambda: snapshot)
    req = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))
    for scoped, expected in [(True, {"gold": quote}), (False, snapshot)]:
        response = await broker_data.quote_stream(req, gold_only=scoped)
        assert response.headers["cache-control"] == "no-store"
        assert json.loads((await anext(response.body_iterator)).removeprefix("data: ")) == expected
        await response.body_iterator.aclose()


def test_radar_uses_only_the_chart_snapshot():
    bars = terminal.clean([row("15:45"), row("16:00")], NOW)
    radar = terminal.model_snapshot("XAUUSD", bars, NOW)
    assert radar["observed_at"] == "2026-12-30T16:00:00+00:00"
    assert radar["fresh"] and radar["coverage"] == 1
    empty = terminal.model_snapshot("XAUUSD", [], NOW)
    assert not empty["fresh"] and not empty["candidates"] and empty["observed_at"] is None
