from datetime import datetime, timezone
from app.services.macro_indicators_service import summarize
NOW = datetime(2026,12,2,tzinfo=timezone.utc)
def test_core_pce_yoy_exact_month():
    rows = [{"date":"2025-10-01","value":100},{"date":"2026-09-01","value":103},{"date":"2026-10-01","value":104}]
    r = summarize("PCEPILFE", rows, NOW)
    assert r["yoy_pct"] == 4
    assert r["change"] == 1
    assert r["state"] == "recent"
def test_missing_data():
    assert summarize("VIXCLS", [], NOW)["state"] == "missing"
def test_no_future_observation():
    assert summarize("DFII10",[{"date":"2026-12-03","value":2}],NOW)["value"] is None
