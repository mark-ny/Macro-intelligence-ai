from datetime import datetime, timezone
import pytest
from app.services.market_data_service import validate_daily_bars
from app.services.performance_service import _max_drawdown_pct

NOW = datetime(2026, 1, 12, tzinfo=timezone.utc)
BAR = {"datetime": "2026-01-09", "open": 100, "high": 105, "low": 95, "close": 101}

def test_valid_weekend_feed():
    validate_daily_bars([BAR], NOW)

@pytest.mark.parametrize("bars", [
    [], [BAR, BAR], [{**BAR, "close": float("nan")}],
    [{**BAR, "low": 102}], [{**BAR, "datetime": "2025-12-01"}],
    [{**BAR, "datetime": "2026-01-13"}],
])
def test_reject_invalid_feed(bars):
    with pytest.raises(ValueError):
        validate_daily_bars(bars, NOW)

def test_forecast_drawdown():
    assert _max_drawdown_pct([5, -2, -3, 8]) == -5
