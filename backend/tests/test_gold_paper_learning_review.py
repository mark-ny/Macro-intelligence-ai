from datetime import datetime, timedelta, timezone
from app.services import gold_paper_learning_review as coach

T = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)

def event(n, *, policy="cohort-a", reason="target", kind="closed",
          pnl=20, risk=10, day=None):
    t = T + timedelta(days=n if day is None else day, minutes=n)
    return {"event_id": str(n), "event_at": t.isoformat(), "kind": kind,
            "payload": {"id": str(n), "policy_id": policy, "model": "turtle_soup",
                        "side": 1, "entry_regime": "aligned_normal",
                        "opened_at": (t - timedelta(minutes=15)).isoformat(),
                        "closed_at": t.isoformat(), "reason": reason,
                        "pnl": pnl, "risk_usd": risk}}

def test_no_future_outcomes_or_duplicate_inference():
    rows = [event(1), event(1), event(2), event(80)]
    result = coach.summarize(rows, T + timedelta(days=3))
    c = result["policies"][0]
    assert c["known_market_outcomes"] == 2 and c["net_r"] == 4
    assert c["next_step"] == "collect_more_paper_outcomes"
    assert not c["research_review_ready"]
    assert result["automatic_promotion"] is False
    assert result["retrained"] is False

def test_unknown_and_operator_exits_not_market_mistakes():
    rows = [event(1, kind="coverage_unknown", reason="quote_coverage_gap", pnl=None),
            event(2, reason="admin_pause", pnl=-5),
            event(3, reason="daily_loss_guard", pnl=-5),
            event(4, reason="stop", pnl=-10)]
    c = coach.summarize(rows, T + timedelta(days=6))["policies"][0]
    assert c["events"] == 4 and c["known_market_outcomes"] == 1
    assert c["unknown_coverage"] == 1 and c["operational_exits"] == 2
    assert c["mean_net_r"] == -1
    assert c["exit_reasons"]["stop_loss"] == 1
    assert c["next_step"] == "review_coverage"

def test_policies_never_pool_or_inherit_readiness():
    rows = ([event(i, policy="cohort-a") for i in range(41)]
            + [event(100, policy="cohort-b", reason="stop", pnl=-10)])
    result = coach.summarize(rows, T + timedelta(days=110))
    a, b = result["policies"]
    assert a["policy_id"] == "cohort-a" and a["research_review_ready"]
    assert a["next_step"] == "test_retraining_challenger_on_unseen_data"
    assert b["policy_id"] == "cohort-b" and not b["research_review_ready"]
    assert b["mean_net_r"] == -1
    assert all(x["model"] == "turtle_soup" for x in a["contexts"])

def test_review_decline_without_auto_promotion():
    rows = [event(i, pnl=15 if i < 20 else -10, reason="target" if i < 20 else "stop")
            for i in range(40)]
    cohort = coach.summarize(rows, T + timedelta(days=42))["policies"][0]
    assert cohort["drift"] == "review_decline"
    assert cohort["next_step"] == "review_recent_deterioration"
    assert cohort["prior_mean_net_r"] == 1.5 and cohort["recent_mean_net_r"] == -1

def test_invalid_evidence_excluded():
    bad = event(1)
    bad["payload"]["risk_usd"] = float("nan")
    no_policy = event(2)
    no_policy["payload"].pop("policy_id")
    future_close = event(3)
    future_close["payload"]["closed_at"] = (T + timedelta(days=300)).isoformat()
    report = coach.summarize([bad, no_policy, future_close], T + timedelta(days=10))
    assert report["terminal_events"] == 1  # Invalid settled event remains auditable.
    cohort = report["policies"][0]
    assert cohort["known_market_outcomes"] == 0 and cohort["mean_net_r"] is None
    assert cohort["exit_reasons"]["invalid_outcome_data"] == 1
