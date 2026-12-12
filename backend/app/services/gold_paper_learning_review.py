"""Read-only Gold paper-trade learning review.

Separates observed virtual results from infrastructure and operator exits.
Does not change strategy, Q weights, paper state, model selection or live orders.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from math import isfinite
from app.services import tickerall_service as feed, gold_broker_paper as paper

VERSION = "gold-paper-learning-review-v1"
MAX_EVENTS = 500
MIN_RETRAIN_OUTCOMES = 40
MIN_RETRAIN_DAYS = 10

def _number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and isfinite(value))

def _time(value):
    try:
        return feed.parse(value)
    except (TypeError, ValueError, KeyError, feed.FeedError):
        return None

def _meaning(reason, kind):
    if kind == "coverage_unknown" or reason == "quote_coverage_gap":
        return "data_coverage"
    if reason in ("admin_pause", "daily_loss_guard"):
        return "operator_or_risk_guard"
    if reason == "stop":
        return "stop_loss"
    if reason == "time_exit":
        return "time_exit"
    if reason == "target":
        return "target"
    return "other_exit"

def summarize(rows, as_of):
    """Only completed, causally available virtual outcomes; no future leakage."""
    as_of = _time(as_of.isoformat() if isinstance(as_of, datetime) else as_of)
    if not as_of:
        raise ValueError("Valid review time required")
    valid = []
    seen = set()
    for row in sorted(rows[:MAX_EVENTS], key=lambda r: str(r.get("event_at", ""))):
        kind = row.get("kind")
        p = row.get("payload") or {}
        if kind not in ("closed", "coverage_unknown") or not isinstance(p, dict):
            continue
        pid, tid = p.get("policy_id"), p.get("id")
        if not isinstance(pid, str) or not pid or not isinstance(tid, str) or not tid:
            continue
        key = (pid, tid)
        event_at, opened, closed = (_time(row.get("event_at")),
                                    _time(p.get("opened_at")), _time(p.get("closed_at")))
        if (key in seen or not event_at or not opened or not closed or
                not opened < closed <= as_of or event_at > as_of):
            continue
        seen.add(key)
        reason = p.get("reason")
        label = _meaning(reason, kind)
        known = (kind == "closed" and _number(p.get("pnl"))
                 and _number(p.get("risk_usd")) and p["risk_usd"] > 0)
        # Operator-initiated and risk-guard exits are operational evidence,
        # not proof that an entry pattern's market direction was wrong.
        if kind == "closed" and not known:
            label = "invalid_outcome_data"
        eligible = bool(known and label not in ("operator_or_risk_guard",))
        valid.append({
            "policy_id": pid, "model": str(p.get("model") or "unknown"),
            "side": p.get("side"), "regime": str(p.get("entry_regime") or "unclassified"),
            "closed_at": closed.isoformat(), "day": closed.date().isoformat(),
            "reason": label, "known": bool(known), "eligible": eligible,
            "net_r": p["pnl"] / p["risk_usd"] if eligible else None,
            "pnl": p["pnl"] if eligible else None,
            "target_win": bool(eligible and reason == "target" and p["pnl"] > 0)
        })
    buckets = defaultdict(list)
    for item in valid:
        buckets[item["policy_id"]].append(item)
    cohorts = []
    for pid, items in sorted(buckets.items()):
        market = sorted((x for x in items if x["eligible"]), key=lambda x: x["closed_at"])
        eligible_count = len(market)
        distinct_days = len({x["day"] for x in market})
        recent = market[-20:]
        prior = market[-40:-20] if eligible_count >= 40 else []
        recent_mean = sum(x["net_r"] for x in recent) / len(recent) if recent else None
        prior_mean = sum(x["net_r"] for x in prior) / len(prior) if prior else None
        net_r = sum(x["net_r"] for x in market)
        drift = ("review_decline" if recent_mean is not None and prior_mean is not None
                 and recent_mean < prior_mean - .25 else
                 "no_large_decline_observed" if prior else "insufficient_samples")
        sample_ready = eligible_count >= MIN_RETRAIN_OUTCOMES and distinct_days >= MIN_RETRAIN_DAYS
        kinds = Counter(x["reason"] for x in items)
        contexts = defaultdict(list)
        for item in market:
            contexts[(item["model"], str(item["side"]), item["regime"])].append(item["net_r"])
        groups = [{"model": k[0], "side": k[1], "regime": k[2],
                   "outcomes": len(v), "mean_net_r": round(sum(v) / len(v), 4)}
                  for k,v in sorted(contexts.items())]
        cohorts.append({
            "policy_id": pid, "events": len(items), "known_market_outcomes": eligible_count,
            "distinct_days": distinct_days, "unknown_coverage": kinds["data_coverage"],
            "operational_exits": kinds["operator_or_risk_guard"],
            "wins": sum(x["target_win"] for x in market),
            "positive_pnl": sum(x["pnl"] > 0 for x in market),
            "mean_net_r": round(net_r / eligible_count, 4) if eligible_count else None,
            "net_r": round(net_r, 4), "exit_reasons": dict(kinds),
            "contexts": groups, "recent_mean_net_r": round(recent_mean, 4) if recent_mean is not None else None,
            "prior_mean_net_r": round(prior_mean, 4) if prior_mean is not None else None,
            "drift": drift, "research_review_ready": sample_ready,
            "next_step": ("review_coverage" if kinds["data_coverage"] > len(items) * .05
                          else "collect_more_paper_outcomes" if not sample_ready
                          else "review_recent_deterioration" if drift == "review_decline"
                          else "test_retraining_challenger_on_unseen_data"),
            "last_outcome_at": items[-1]["closed_at"]
        })
    return {
        "version": VERSION, "as_of": as_of.isoformat(),
        "state": "observed" if valid else "collecting_virtual_outcomes",
        "terminal_events": len(valid), "policies": cohorts,
        "minimum_market_outcomes_for_review": MIN_RETRAIN_OUTCOMES,
        "minimum_distinct_days_for_review": MIN_RETRAIN_DAYS,
        "paper_only": True, "retrained": False, "automatic_promotion": False,
        "methodology": (
            "TickerAll sampled virtual outcomes only, limited to the newest 500 terminal events. "
            "Known net R is realized simulated P&L divided by recorded planned risk. "
            "Unknown coverage and operator/risk exits are not labeled market mistakes. "
            "Outcomes are selected-policy observations, not randomized independent trades; "
            "sample sufficiency is only a manual retraining-review trigger, never a "
            "profitability claim, signal qualification, or automatic promotion."
        )
    }

def report():
    if not feed.configured() or not paper.learning.symbol():
        return summarize([], feed.now())
    rows = (paper.table("broker_paper_journal")
            .in_("kind", ["closed", "coverage_unknown"])
            .order("event_at", desc=True).limit(MAX_EVENTS).execute().data)
    return summarize(rows, feed.now())
