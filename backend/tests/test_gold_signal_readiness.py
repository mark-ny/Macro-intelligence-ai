from datetime import datetime, timedelta, timezone
from app.services import gold_signal_readiness as g

NOW = datetime(2026, 12, 12, 10, 15, tzinfo=timezone.utc)

def evidence(monkeypatch):
    monkeypatch.setattr(g.validation, "evidence", lambda _stats, _now: {
        "alert_eligible": True, "policy_id": "gold:p1",
        "outcomes": 120, "distinct_days": 25,
        "mean_net_r": 0.2, "wilson_lower": .81, "drift_state": "stable"
    })

def snapshot(calendar="reviewed_open", news=True, paused=False, quote_age=2):
    q = {"fresh": True, "timestamp": (NOW-timedelta(seconds=quote_age)).isoformat(),
         "bid": 200., "ask": 200.2}
    candidate = {"model": "turtle_soup", "policy_id": "gold:p1",
                 "accuracy_gate": True, "side": 1, "direction": "long",
                 "entry": 200, "stop": 197, "target": 207,
                 "expires_at": (NOW+timedelta(seconds=15)).isoformat()}
    result = g.assess(now=NOW, paper_row={"paused": paused, "state": {"validation": {}}},
        raw_radar={"qualified": [candidate]}, quote=q,
        native_bars=[{"close": 200, "spread": .2} for _ in range(100)],
        news_allowed=news, calendar_state=calendar)
    return result

def test_signal_is_only_research_and_contains_complete_trade_plan(monkeypatch):
    evidence(monkeypatch)
    r = snapshot()
    assert r["action"] == "BUY"
    assert r["preview"]["entry"] == 200.2
    assert r["preview"]["stop_loss"] == 197
    assert r["preview"]["take_profit"] == 207
    assert r["preview"]["estimated_net_rr"] >= 1.5
    assert r["real_orders"] is False and r["execution"] == "disabled"
    assert r["checks"]["explicit_live_order_approval"] is False
    assert r["checks"]["real_fill_costs_verified"] is False

def test_fail_closed_for_unknown_calendar_stale_quote_and_news(monkeypatch):
    evidence(monkeypatch)
    for opts in ({"calendar": "unknown"},
                 {"calendar": "reviewed_closed"}, {"news": False},
                 {"paused": True}, {"quote_age": 100}):
        r = snapshot(**opts)
        assert r["action"] == "WAIT" and r["preview"] is None
        assert r["real_orders"] is False

def test_fail_closed_without_model_evidence():
    r = g.assess(now=NOW, paper_row=None, raw_radar={"qualified": []},
        quote=None, native_bars=[], news_allowed=False, calendar_state="unknown")
    assert r["action"] == "WAIT"
    assert r["observed_cost_coverage"]["fraction"] is None
    assert not r["checks"]["paper_outcomes_100"]
    assert not r["checks"]["native_bar_spreads_measured"]
    assert r["execution"] == "disabled"
