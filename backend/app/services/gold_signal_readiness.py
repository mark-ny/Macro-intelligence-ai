"""Fail-closed Gold research signal envelope and live-pilot readiness.

This service reads model-gated virtual signals. No broker order API exists
here. Readiness is descriptive; human approval and separate live execution
architecture are required before any future real-money pilot.
"""
import asyncio
from app.services import (
    tickerall_service as feed, tickerall_stream as stream,
    gold_broker_learning as learning, gold_broker_runtime as runtime,
    gold_broker_paper as paper, gold_broker_radar as radar,
    gold_signal_validation as validation, broker_session_calendar as calendar,
    research_news_guard as news
)

def assess(*, now, paper_row, raw_radar, quote, native_bars, news_allowed, calendar_state):
    state = (paper_row or {}).get("state") or {}
    paused = bool(not paper_row or paper_row.get("paused", True))
    stats = state.get("validation")
    evidence = validation.evidence(stats, now)
    bars = [b for b in native_bars if b.get("close") and b.get("close") > 0]
    spread_known = sum(1 for b in bars if isinstance(b.get("spread"), (int, float))
                       and b["spread"] >= 0)
    coverage = {"recent_bars": len(bars), "observed_bar_spreads": spread_known,
                "fraction": round(spread_known / len(bars), 4) if bars else None,
                "verifies_actual_fills": False}
    action = "WAIT"
    preview = None
    reason = "awaiting_model_qualified_setup"
    proposals = (raw_radar or {}).get("qualified") or []
    candidate = proposals[0] if proposals else None
    if paused:
        reason = "paper_simulation_paused"
    elif not evidence["alert_eligible"]:
        reason = "insufficient_prospective_model_evidence"
    elif not news_allowed:
        reason = "news_protection_not_clear"
    elif calendar_state != "reviewed_open":
        reason = "session_not_approved"
    elif not paper.quote_valid(quote, now):
        reason = "no_fresh_executable_bid_ask"
    elif candidate and candidate.get("policy_id") == evidence["policy_id"] and candidate.get("accuracy_gate"):
        try:
            if now < feed.parse(candidate["expires_at"]):
                live_quote = radar.qualify(candidate, quote, now)
                if live_quote:
                    action = "BUY" if candidate["side"] == 1 else "SELL"
                    preview = {
                        "action": action, "model": candidate["model"],
                        "policy_id": candidate["policy_id"], "entry": live_quote["entry"],
                        "stop_loss": live_quote["stop"], "take_profit": live_quote["target"],
                        "estimated_net_rr": live_quote["net_rr"],
                        "quote_at": live_quote["quote_at"],
                        "expires_at": live_quote["expires_at"],
                        "reason": candidate.get("reason", "model_gated_ict_setup"),
                        "basis": "sampled_quote_research_only"
                    }
                    reason = "qualified_research_preview"
        except (KeyError, TypeError, ValueError, feed.FeedError):
            reason = "candidate_revalidation_failed"
    return {
        "action": action, "reason": reason, "preview": preview,
        "paper_paused": paused, "model_alert_eligible": bool(evidence["alert_eligible"]),
        "model_outcomes": evidence["outcomes"],
        "model_distinct_days": evidence["distinct_days"],
        "model_mean_net_r": evidence["mean_net_r"],
        "model_wilson_lower": evidence["wilson_lower"],
        "model_drift": evidence["drift_state"],
        "observed_cost_coverage": coverage,
        "checks": {
            "paper_outcomes_100": evidence["outcomes"] >= 100,
            "paper_distinct_days_20": evidence["distinct_days"] >= 20,
            "positive_model_net_r": evidence["mean_net_r"] is not None and evidence["mean_net_r"] > 0,
            "model_evidence_gate": evidence["alert_eligible"],
            "native_bar_spreads_measured": len(bars) >= 50 and spread_known == len(bars),
            "fresh_bid_ask": paper.quote_valid(quote, now),
            "news_guard_clear": bool(news_allowed),
            "calendar_reviewed_open": calendar_state == "reviewed_open",
            "real_fill_costs_verified": False,
            "independent_live_broker_validation": False,
            "explicit_live_order_approval": False
        },
        "execution": "disabled", "real_orders": False,
        "research_only": True,
        "methodology": (
            "Only model-qualified, unexpired, fresh bid/ask Gold setups can be "
            "shown as BUY/SELL research previews. Otherwise WAIT. Model evidence is "
            "recorded sampled virtual fills, not proof of executable broker fills. "
            "Bar spread is never treated as real fills. No real trading route exists."
        )
    }

async def report():
    if not feed.configured() or not learning.symbol():
        return {"action": "WAIT", "reason": "broker_data_not_configured",
                "preview": None, "real_orders": False, "research_only": True,
                "execution": "disabled"}
    now = feed.now()
    def read():
        row = paper.load_state(False)
        raw = runtime.status().get("radar") or {}
        quote = stream.snapshot().get("quotes", {}).get(learning.symbol())
        bars = learning.read("M15", 100)
        session = calendar.status(learning.symbol(), now)
        try:
            from app.services import provider_health_history as health
            spread_history = health.report("tickerall", now).get("quote_spread_evidence")
        except Exception:
            spread_history = None
        return row, raw, quote, bars, session.get("state"), spread_history
    row, raw, quote, bars, session_state, quote_spreads = await asyncio.to_thread(read)
    try:
        guard = await news.check(now)
        allowed = guard.get("allowed") is True
    except Exception:
        allowed = False
    result = assess(now=now, paper_row=row, raw_radar=raw, quote=quote,
                    native_bars=bars, news_allowed=allowed,
                    calendar_state=session_state)
    result["observed_quote_spreads"] = quote_spreads
    proposals = raw.get("qualified") or []
    if proposals:
        from app.services import gold_paper_adaptive_cycle as cycle
        try:
            result["adaptive_shadow"] = await asyncio.to_thread(cycle.shadow_vote, proposals[0])
        except Exception:
            result["adaptive_shadow"] = {"state": "shadow_evidence_unavailable",
                                         "decision": "no_vote", "real_orders": False}
    else:
        result["adaptive_shadow"] = {"state": "no_research_proposal",
                                     "decision": "no_vote", "real_orders": False}
    return result
