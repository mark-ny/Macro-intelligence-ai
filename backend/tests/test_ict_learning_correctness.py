from datetime import datetime, timezone
from app.services.ict_service import grade_learning_record

def test_wick_does_not_turn_losing_prediction_into_win():
    bars = [{"datetime": "2026-01-02", "close": 100, "high": 120},
            {"datetime": "2026-01-03", "close": 95, "high": 130}]
    now = datetime(2026, 1, 4, tzinfo=timezone.utc)
    record = {"generated_at": "2026-01-01T12:00:00+00:00", "prediction": "BUY"}
    result = grade_learning_record(record, bars, 1, now)
    assert result["result"] == "LOSS"
    assert result["reward"] == -5
    record["prediction"] = "SELL"
    assert grade_learning_record(record, bars, 1, now)["reward"] == 5
    record["prediction"] = "WAIT"
    assert grade_learning_record(record, bars, 1, now)["result"] == "NEUTRAL"
