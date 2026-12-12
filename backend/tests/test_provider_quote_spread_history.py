from datetime import datetime,timedelta,timezone
from app.services import provider_health_history as health

NOW=datetime(2026,12,12,10,30,tzinfo=timezone.utc)

def quote(age=4,bid=200,ask=200.2,fresh=True):
    return {"timestamp":(NOW-timedelta(seconds=age)).isoformat(),
            "bid":bid,"ask":ask,"fresh":fresh}

def test_observed_quote_spread_is_actual_sample_not_fill():
    result=health.observed_tick_spread(quote(),NOW)
    assert result["basis"]=="sampled_native_bid_ask_tick"
    assert result["spread_price"]==.2
    assert 9<result["spread_bps"]<11
    assert result["actual_fill_verified"] is False
    assert result["quote_at"]==quote()["timestamp"]

def test_reject_stale_crossed_future_or_invalid_quotes():
    for q in (quote(age=21),quote(age=-5),quote(bid=0),quote(ask=199),
              quote(fresh=False),quote(bid=float("nan")),{}):
        assert health.observed_tick_spread(q,NOW) is None

def test_real_time_quote_spread_not_candle_reconstruction():
    result=health.observed_tick_spread(quote(),NOW)
    assert "historical_bar_spread" not in result
    assert "fill_price" not in result
