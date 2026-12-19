"""Candle-only follow-up of observed decisions. Never a fill or policy input."""
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import mean
from functools import lru_cache

from app.services import gold_broker_learning as engine, tickerall_service as feed
from app.services.gold_session_specialists import session
from app.services.intraday_models_service import MODELS

STEP = timedelta(minutes=5)
VERSION = "gold-rejection-review-v1"
REASONS = {"practice": {"m5_breakout_unconfirmed"},
           "qualified": {"timeframes_not_aligned", "awaiting_m5_confirmation"}}


def confirmation(bars, side):
    """Compare the breakout rule with two directional closes in the last three bars."""
    for i in range(2, 5):
        prior = bars[i-2:i]
        level = max(b["high"] for b in prior) if side == 1 else min(b["low"] for b in prior)
        if side * (bars[i]["close"] - level) > 0:
            return "breakout"
    a, b, c = bars[-3:]
    if (side * (b["close"] - a["close"]) > 0 and side * (c["close"] - b["close"]) > 0
            and side * (c["close"] - bars[1]["close"]) > 0):
        return "two_closes_only"
    return "neither"


def review(rows, m5, cutoff):
    bars = {}
    for b in m5:
        t = feed.parse(b["datetime"])
        if t + STEP <= cutoff:
            # Ambiguous duplicate timestamps cannot establish contiguous coverage.
            bars[t] = None if t in bars else b
    observed = defaultdict(list)
    for row in rows:
        at = feed.parse(row["frozen_at"])
        if at > cutoff:
            continue
        for d in row["historical"]["decisions"]:
            if (d.get("lane") not in REASONS or d.get("model") not in MODELS
                    or d.get("side") not in (-1, 1) or not d.get("confirmed_at")):
                continue
            start = feed.parse(d["confirmed_at"])
            # The original setup rolls off at +20 min. Ignore stale snapshots.
            if start <= at < start + 4*STEP:
                key = (start, d["model"], d["side"], d["lane"])
                observed[key].append((at, d))

    groups = defaultdict(list)
    excluded = Counter()
    for (start, model, side, lane), checks in observed.items():
        # Do not classify an early wait as a final rejection. Require an
        # observation in the last eligible slot (+10 qualified, +15 practice).
        until = start + (4 if lane == "practice" else 3)*STEP
        checks = sorted(((t, d) for t, d in checks if t < until), key=lambda x: x[0])
        if not checks or checks[-1][0] < until - STEP:
            excluded["incomplete_decision_window"] += 1
            continue
        final = checks[-1][1]
        reason = final["reason"]
        if (reason not in REASONS[lane] or any(d["reason"] in
                {"technical_candidate_ready", "virtual_entry_recorded", "qualified_candidate_selected"} for _, d in checks)):
            excluded["other_or_accepted"] += 1
            continue
        # Both lanes use the same reference, the first closed candle after
        # all three possible confirmations. Never use the pre-decision price.
        if start + 10*STEP > cutoff:
            excluded["pending"] += 1
            continue
        path = [bars.get(start + i*STEP) for i in range(-2, 10)]
        if any(b is None for b in path):
            excluded["missing_m5_coverage"] += 1
            continue
        rule = confirmation(path[:5], side)
        votes = final.get("timeframe_votes") or {}
        alignment = "unknown"
        if all(votes.get(f) in (-1, 0, 1) for f in ("M15", "H1", "H4")):
            signed = [side*votes[f] for f in ("M15", "H1", "H4")]
            alignment = ("opposed" if -1 in signed else "unanimous" if sum(signed) == 3
                         else "two_plus_neutral" if sum(signed) == 2 else "weak")
        change = side * (path[-1]["close"] / path[5]["close"] - 1) * 100
        groups[lane, reason, session(start), model, side, rule, alignment].append(change)
    return {"version": VERSION, "state": "directional_review", "excluded": dict(excluded),
            "as_of": feed.iso(cutoff), "distinct_setup_lanes": len(observed),
            "groups": [{"lane": lane, "reason": reason, "session": s, "model": model,
                        "side": side, "confirmation": rule, "alignment": alignment,
                        "n": len(moves), "favorable": sum(m > 0 for m in moves),
                        "mean_signed_move_pct": round(mean(moves), 6)}
                       for (lane, reason, s, model, side, rule, alignment), moves in sorted(groups.items())],
            "note": "Bid-close movement from +20 to +50 minutes after setup. Overlapping observations, not fills or profit.",
            "automatic_promotion": False, "real_orders": False}


def report(version):
    return _cached(feed.dataset(), engine.symbol(), int(feed.now().timestamp()) // 300, version)


@lru_cache(maxsize=2)
def _cached(dataset, symbol, slot, version):
    """At most one repeated dashboard read per native scope and M5 slot."""
    return recent(engine.read("M5", 320), version)


def recent(m5, version):
    if not m5:
        return {"state": "awaiting_m5"}
    # Anchor to market data, so weekend polling cannot evict Friday's decisions.
    end = min(feed.now(), feed.parse(m5[-1]["datetime"]) + STEP)
    start = end - timedelta(days=1)
    rows = (engine.scoped("broker_learning_cohorts").select("frozen_at,historical")
            .eq("dataset", feed.dataset()).eq("symbol", engine.symbol())
            .like("version", version+"-%").gte("frozen_at", feed.iso(start))
            .lt("frozen_at", feed.iso(end)).order("frozen_at", desc=True)
            .limit(600).execute().data or [])
    report = review(rows, m5, end)
    report.update(snapshot_limit_reached=len(rows) == 600, since=feed.iso(start))
    return report
