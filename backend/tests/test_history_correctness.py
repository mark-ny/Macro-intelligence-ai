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
