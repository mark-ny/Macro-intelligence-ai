from datetime import datetime,timezone
from app.services.research_forecast_service import score_factors, macro_direction, completed_bars

def test_insufficient_coverage_and_stale_market():
    assert score_factors("NQ", {"daily":1}, True)["decision"] == "neutral"
    assert score_factors("XAUUSD", {k:1 for k in ["daily","weekly","monthly","dollar","real_yields"]}, False)["decision"] == "neutral"

def test_full_coverage_signed_scores():
    factors = {k:1 for k in ["daily","weekly","monthly","dollar","real_yields","volatility","credit"]}
    result = score_factors("NQ", factors, True)
    assert result == {"decision":"long","score":1.0,"coverage":1.0}
    assert score_factors("XAUUSD", {k:-v for k,v in factors.items()}, True)["decision"] == "short"

def test_stale_macro_excluded():
    assert macro_direction({"state":"stale","change":10}, 0.1) is None
    assert macro_direction({"state":"recent","change":0.2}, 0.1) == -1
    assert macro_direction({"state":"recent","change":-0.2}, 0.1) == 1

def test_today_bar_excluded():
    bars = [{"datetime":"2026-12-02"},{"datetime":"2026-12-01"}]
    assert completed_bars(bars,datetime(2026,12,2,tzinfo=timezone.utc)) == [bars[1]]
