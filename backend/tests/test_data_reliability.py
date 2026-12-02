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


def test_ignore_unfinished_daily_before_parsing_ohlc():
    from app.services.market_data_service import completed_daily_values
    assert completed_daily_values([BAR,{"datetime":"2026-01-12","open":None}],NOW)==[BAR]

def test_identical_duplicates_only():
    from app.services.market_data_service import completed_daily_values,MarketFeedError
    assert completed_daily_values([BAR,BAR],NOW)==[BAR]
    with pytest.raises(MarketFeedError,match="ConflictingDailyDuplicates"):
        completed_daily_values([BAR,{**BAR,"close":102}],NOW)

@pytest.mark.parametrize("row,code",[
    ({**BAR,"low":102},"InconsistentCompletedOHLC"),
    ({**BAR,"close":float("nan")},"InvalidCompletedOHLC"),
    ({**BAR,"datetime":"2026-01-13"},"FutureDailyCandle"),
    ({**BAR,"datetime":"2025-12-01"},"StaleCompletedDailyFeed"),
])
def test_completed_validation_safe_diagnostic(row,code):
    from app.services.market_data_service import completed_daily_values,MarketFeedError
    with pytest.raises(MarketFeedError,match=code):
        completed_daily_values([row],NOW)

def test_incremental_overlap_and_bootstrap():
    from app.services.market_data_service import refresh_window,require_overlap,MarketFeedError
    assert refresh_window(1600,"2026-01-09",NOW)==60
    assert refresh_window(800,"2026-01-09",NOW)==1500
    assert refresh_window(1600,"2025-01-01",NOW)==1500
    require_overlap([BAR],"2026-01-09",True)
    with pytest.raises(MarketFeedError,match="MissingRecentHistoryOverlap"):
        require_overlap([BAR],"2026-01-08",True)


def test_daily_request_has_explicit_completed_date_boundary():
    from app.services.market_data_service import daily_request_params
    now=datetime(2026,12,2,20,15,tzinfo=timezone.utc)
    params=daily_request_params("XAU/USD",60,"test",now)
    assert params["end_date"]=="2026-12-02"
    assert params["interval"]=="1day" and params["outputsize"]==60
    assert params["symbol"]=="XAU/USD"
