from datetime import datetime, timedelta, timezone
from copy import deepcopy
from app.services import gold_paper_adaptive_cycle as learner

T = datetime(2026, 1, 2, tzinfo=timezone.utc)

def event(n, policy="gold:test", pnl=10, reason="target", kind="closed", opened=None):
    close = T + timedelta(days=n, minutes=40)
    op = opened or close - timedelta(minutes=15)
    return {
        "event_id": f"{policy}:{n}", "event_at": close.isoformat(), "kind": kind,
        "payload": {"id": f"{n}", "policy_id": policy,
                    "opened_at": op.isoformat(), "closed_at": close.isoformat(),
                    "model": "turtle_soup", "side": 1,
                    "entry_regime": "aligned_normal", "reason": reason,
                    "pnl": pnl, "risk_usd": 10}
    }

def sample(n=50, policy="gold:test"):
    return learner.completed([event(i, policy=policy, pnl=20 if i % 3 else -10,
                                    reason="stop" if i % 3 == 0 else "target")
                               for i in range(n)],
                              T + timedelta(days=n + 3))

def test_input_filtering_is_causal_and_keeps_policies_isolated():
    a = event(1)
    future = event(30)
    unknown = event(2, kind="coverage_unknown", pnl=None)
    stopped = event(3, reason="admin_pause", pnl=-3)
    no_risk = event(4)
    no_risk["payload"]["risk_usd"] = float("nan")
    p2 = event(5, policy="other")
    result = learner.completed([a, deepcopy(a), future, unknown, stopped,
                                no_risk, p2], T + timedelta(days=6))
    assert len(result) == 2
    assert {x["policy_id"] for x in result} == {"gold:test", "other"}
    assert {x["trade_id"] for x in result} == {"1", "5"}

def test_training_updates_weights_and_is_reproducible():
    rows = sample()
    artifact, history = learner.train(rows, T + timedelta(days=60))
    assert artifact["examples"] == 50
    assert history["training_updates"] == 50 * 3
    assert history["development_updates"] == 37 * 3
    assert history["holdout_examples"] == 13
    assert artifact["weights"]
    assert history["nonzero_weights"] > 0
    assert learner.train(rows, T + timedelta(days=60))[0]["weight_hash"] == artifact["weight_hash"]
    assert artifact["weight_hash"] == learner.digest(artifact["weights"])
    assert history["automatic_promotion"] is False

def test_only_future_opened_positions_enter_frozen_evaluation():
    a, _ = learner.train(sample(50), T + timedelta(days=60))
    frozen = T + timedelta(days=60)
    old = event(61, opened=T + timedelta(days=59))
    newer = [event(i) for i in range(62, 92)]
    examples = learner.completed([old, *newer], T + timedelta(days=95))
    forward = learner.prospective(a, frozen.isoformat(), examples)
    assert forward["observations"] == 30
    assert forward["state"] == "review_required"
    assert forward["evaluation"]["total"] == 30
    assert forward["real_orders"] is False
    assert forward["automatic_promotion"] is False

def test_future_evidence_does_not_retrain_frozen_weights():
    a, _ = learner.train(sample(50), T + timedelta(days=60))
    prior_hash = a["weight_hash"]
    examples = learner.completed([event(i, pnl=-10) for i in range(65, 95)],
                                 T + timedelta(days=100))
    r = learner.prospective(a, (T + timedelta(days=60)).isoformat(), examples)
    assert r["frozen_weight_hash"] == prior_hash
    assert learner.digest(a["weights"]) == prior_hash
    assert r["evaluation"]["all_recorded_trades"]["mean_net_r"] == -1
    altered = deepcopy(a)
    altered["weights"]["turtle_soup|1|aligned_normal"]["q"] = 100
    try:
        learner.prospective(altered, (T + timedelta(days=60)).isoformat(), examples)
        assert False, "Unverified weights must be rejected"
    except ValueError as exc:
        assert str(exc) == "FrozenWeightsChanged"

def test_weak_context_remains_paper_wait():
    rows = sample(50)
    weights, updates = learner.fit_weights(rows)
    assert updates == len(rows) * 3
    x = {"model": "unseen", "side": 1, "regime": "new"}
    assert learner.score({}, x)["decision"] == "insufficient_evidence"
    assert learner.evaluate(weights, rows)["scope"] == "observed_taken_trades_only"

def test_policy_version_stable_and_distinct():
    assert learner.scope_version("abc") == learner.scope_version("abc")
    assert learner.scope_version("abc") != learner.scope_version("def")

def test_shadow_votes_only_after_freeze_and_never_changes_policy(monkeypatch):
    from types import SimpleNamespace
    rows = sample(50)
    artifact, _ = learner.train(rows, T + timedelta(days=60))
    frozen = (T + timedelta(days=60)).isoformat()
    class Query:
        def order(self, *_args, **_kwargs):return self
        def limit(self, *_args, **_kwargs):return self
        def execute(self):return SimpleNamespace(data=[
            {"artifact":artifact, "frozen_at":frozen}])
    monkeypatch.setattr(learner.feed, "configured", lambda: True)
    monkeypatch.setattr(learner.engine, "symbol", lambda: "XAUUSD")
    monkeypatch.setattr(learner, "get_supabase", lambda: object())
    monkeypatch.setattr(learner, "cohort_query", lambda *_args: Query())
    proposal = {
        "policy_id": "gold:test", "model": "turtle_soup",
        "side": 1, "entry_regime": "aligned_normal",
        "confirmed_at": (T + timedelta(days=61)).isoformat()
    }
    r = learner.shadow_vote(proposal)
    assert r["state"] == "frozen_shadow_scored"
    assert r["context_samples"] >= 8
    assert r["decision"] in ("paper_select", "paper_wait")
    assert r["weight_hash"] == artifact["weight_hash"]
    assert r["automatic_promotion"] is False and r["real_orders"] is False
    prior = learner.shadow_vote({**proposal, "confirmed_at": frozen})
    assert prior["state"] == "proposal_not_after_freeze"
    bad = deepcopy(artifact)
    bad["weight_hash"] = "0000"
    monkeypatch.setattr(learner, "cohort_query",
                        lambda *_args: type("B", (), {
                            "order":lambda self,*a,**k:self,
                            "limit":lambda self,*a,**k:self,
                            "execute":lambda self:SimpleNamespace(data=[{
                                "artifact":bad, "frozen_at":frozen}])
                        })())
    assert learner.shadow_vote(proposal)["state"] == "frozen_artifact_invalid"
