from datetime import datetime, timedelta, timezone
from app.services import gold_practice_lane as practice
from app.services import gold_broker_paper as paper
from app.services import gold_broker_learning as learning

NOW = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)


def test_practice_open_and_close_are_simulated_and_not_qualified(monkeypatch):
    monkeypatch.setattr(paper.learning, "symbol", lambda: "XAUUSDm")
    s = paper.initial()
    quote = {"fresh": True, "timestamp": NOW.isoformat(), "bid": 100., "ask": 100.01}
    candidate = {"model": "turtle_soup", "side": 1, "stop": 99., "target": 103.,
                 "confirmed_at": (NOW - timedelta(minutes=5)).isoformat(),
                 "expires_at": (NOW + timedelta(seconds=20)).isoformat(),
                 "entry_regime": "aligned_normal", "policy_id": "qualified-policy",
                 "accuracy_gate": True, "net_rr": 2.}
    s, paused, event = practice.advance(s, False, quote, candidate, NOW)
    assert not paused and event[1] == "opened"
    assert s["active"]["policy_id"] == practice.VERSION
    assert not s["active"]["accuracy_gate"]
    assert "validation" not in s
    later = NOW + timedelta(seconds=10)
    s, paused, event = practice.advance(s, False, {"fresh": True, "timestamp": later.isoformat(),
        "bid": 103., "ask": 103.01}, None, later)
    assert event[1] == "closed" and event[2]["reason"] == "target"
    assert event[2]["execution"] == "simulation_only" and not event[2]["accuracy_gate"]
    assert s["wins"] == 1 and s["equity"] > 10000
    assert "validation" not in s
    fit = practice.feedback.fit([{"event_id": event[0], "kind": event[1],
        "event_at": later.isoformat(), "payload": event[2]}], later)
    assert fit["examples"] == 1


def test_practice_scope_and_exploration(monkeypatch):
    monkeypatch.setattr(practice.feed, "dataset", lambda: "a" * 64)
    monkeypatch.setattr(paper.learning, "symbol", lambda: "XAUUSDm")
    assert practice.scope()["dataset"] != "a" * 64
    assert len(practice.scope()["dataset"]) == 64
    a = {"model": "turtle_soup", "side": 1, "entry_regime": "aligned_normal", "net_rr": 4.}
    b = {**a, "model": "ote", "net_rr": 2.}
    fit = {"buckets": {"turtle_soup|1|aligned_normal": {"n": 9}}}
    assert practice.select([a, b], fit) == b


def test_offline_discovery_uses_development_only(monkeypatch):
    bars = [{"n": i} for i in range(100)]
    data = (None, None, [(1, 1, 1, 0)] * 100, [0] * 100)
    monkeypatch.setattr(learning, "patterns", lambda prefix: [{"model": "ote", "side": 1}])
    def evolve(bars, events, split):
        assert max(events) < split
        return {"state": "no_stable_candidate", "selected": None}
    monkeypatch.setattr(learning, "evolve_rules", evolve)
    result = learning.exploratory_evolution(bars, data, 70)
    assert result["development_patterns"]["ote"] == 47
    assert result["aligned_patterns"]["ote"] == 0
    assert not result["automatic_promotion"] and not result["real_orders"]
    assert result["holdout"] is None
