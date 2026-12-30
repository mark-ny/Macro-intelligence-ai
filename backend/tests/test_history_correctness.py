from datetime import datetime, timezone
import pytest
from app.services.history_service import grade_decision

def dt(day):
    return datetime(2026, 1, day, tzinfo=timezone.utc)

def bars(exit_price):
    return [{"datetime": f"2026-01-{day:02d}", "close": price}
            for day, price in [(1, 80), (2, 100), (3, 101), (4, 102), (5, 103),
                               (6, 104), (7, exit_price), (8, 200)]]

@pytest.mark.parametrize("decision,price,expected,outcome", [
    ("long", 105, 5, "win"), ("short", 95, 5, "win"),
    ("short", 105, -5, "loss"), ("neutral", 105, 0, "neutral"),
])
def test_fixed_horizon_directional_return(decision, price, expected, outcome):
    result = grade_decision(bars(price), dt(1), decision, as_of=dt(9))
    assert result["pnl_pct"] == expected
    assert result["outcome"] == outcome
    assert result["entry_date"] == "2026-01-02"
    assert result["exit_date"] == "2026-01-07"

def test_incomplete_bar_does_not_count():
    assert grade_decision(bars(105), dt(1), "long", as_of=dt(7)) is None


def test_history_pages_existing_grades_by_version_without_per_decision_queries():
    from unittest.mock import MagicMock
    from types import SimpleNamespace
    from app.services.history_service import EVALUATION_VERSION, _load_ungraded

    db = MagicMock()
    outcomes, decisions = MagicMock(), MagicMock()
    db.table.side_effect = {"historical_outcomes": outcomes, "ai_decisions": decisions}.__getitem__
    version = outcomes.select.return_value.eq
    existing = version.return_value.order.return_value.range
    forecasts = decisions.select.return_value.lte.return_value.order.return_value.order.return_value.range
    existing.return_value.execute.side_effect = [
        SimpleNamespace(data=[{"decision_id": i} for i in range(500)]),
        SimpleNamespace(data=[{"decision_id": 501}]),
    ]
    forecasts.return_value.execute.side_effect = [
        SimpleNamespace(data=[{"id": i} for i in range(500)]),
        SimpleNamespace(data=[{"id": 500}, {"id": 501}, {"id": 502}]),
    ]
    assert _load_ungraded(db, dt(8).isoformat()) == [{"id": 500}, {"id": 502}]
    assert version.call_count == 2
    version.assert_called_with("evaluation_version", EVALUATION_VERSION)
    for query in (existing, forecasts):
        assert [c.args for c in query.call_args_list] == [(0, 499), (500, 999)]
    assert db.table.call_count == 4
