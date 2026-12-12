"""Gold virtual-outcome adaptive challenger, research only.

Train Q-value adjustments from observed completed virtual positions with
strict chronological holdouts. Frozen candidates are evaluated only on
decisions opened after freeze. No modifications to trading policy, live
execution, existing price-based models or validation thresholds.
"""
import asyncio
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from math import isfinite
from app.database import get_supabase
from app.services import tickerall_service as feed, gold_broker_learning as engine
from app.services.continuous_learning_service import digest

VERSION = "gold-paper-adaptive-challenger-v1"
MAX_EVENTS = 500
MIN_OUTCOMES = 40
MIN_DAYS = 10
MIN_NEW_OUTCOMES = 20
FORWARD_OUTCOMES = 30
FORWARD_DAYS = 10
MIN_CONTEXT = 8
MAX_POLICIES = 4
LOCK = asyncio.Lock()

def valid_number(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and isfinite(n)

def parse(s):
    try:
        return feed.parse(s)
    except (ValueError, KeyError, TypeError, feed.FeedError, AttributeError):
        return None

def scope_version(policy_id):
    return VERSION + "-" + sha256(policy_id.encode("utf-8")).hexdigest()[:12]

def completed(rows, cutoff):
    """Validated and deduplicated observations; no future labels, no fake fills."""
    limit = parse(cutoff.isoformat() if isinstance(cutoff, datetime) else cutoff)
    if limit is None:
        raise ValueError("Invalid cutoff")
    result = []
    seen = set()
    for row in sorted(rows[:MAX_EVENTS], key=lambda x: str(x.get("event_at", ""))):
        payload = row.get("payload") or {}
        if row.get("kind") != "closed" or not isinstance(payload, dict):
            continue
        policy, trade = payload.get("policy_id"), payload.get("id")
        if not isinstance(policy, str) or not policy or not isinstance(trade, str) or not trade:
            continue
        key = (policy, trade)
        opened, closed, observed = (parse(payload.get("opened_at")),
                                    parse(payload.get("closed_at")),
                                    parse(row.get("event_at")))
        if (key in seen or not opened or not closed or not observed
                or not opened < closed <= limit or observed > limit):
            continue
        seen.add(key)
        pnl, risk = payload.get("pnl"), payload.get("risk_usd")
        if (not valid_number(pnl) or not valid_number(risk) or risk <= 0
                or payload.get("reason") in ("admin_pause", "daily_loss_guard")):
            continue
        model, side = payload.get("model"), payload.get("side")
        if not isinstance(model, str) or not model or side not in (-1, 1):
            continue
        regime = payload.get("entry_regime") or "unclassified"
        if not isinstance(regime, str) or len(regime) > 64:
            continue
        result.append({
            "policy_id": policy, "trade_id": trade,
            "opened_at": opened.isoformat(), "closed_at": closed.isoformat(),
            "closed_day": closed.date().isoformat(),
            "model": model, "side": side, "regime": regime,
            # Preserve raw net R for evaluation, clip only training gradients.
            "net_r": float(pnl / risk),
            "exit_reason": str(payload.get("reason") or "other")[:40]
        })
    return sorted(result, key=lambda x: (x["closed_at"], x["trade_id"]))

def context_keys(item):
    model, side, regime = item["model"], item["side"], item["regime"]
    return (f"{model}|{side}|{regime}", f"{model}|{side}|*", f"*|{side}|*")

def fit_weights(rows):
    weights = {}
    updates = 0
    for item in rows:
        reward = min(4.0, max(-4.0, item["net_r"]))
        for key in context_keys(item):
            bucket = weights.setdefault(key, {"n": 0, "q": 0.0, "wins": 0})
            bucket["n"] += 1
            # Bounded, deterministic online temporal reward adjustment.
            # Here future return beyond a settled position is not projected.
            lr = .25 / (1 + .03 * (bucket["n"] - 1))
            bucket["q"] = round(bucket["q"] + lr * (reward - bucket["q"]), 8)
            bucket["wins"] += int(item["net_r"] > 0)
            updates += 1
    return weights, updates

def score(weights, item):
    for key in context_keys(item):
        bucket = weights.get(key)
        if bucket and bucket["n"] >= MIN_CONTEXT:
            return {"expected_net_r": bucket["q"], "samples": bucket["n"],
                    "context": key, "decision": "paper_select" if bucket["q"] > 0 else "paper_wait"}
    return {"expected_net_r": None, "samples": 0, "context": None, "decision": "insufficient_evidence"}

def evaluate(weights, future):
    scored = [(o, score(weights, o)) for o in future]
    chosen = [o for o, s in scored if s["decision"] == "paper_select"]
    declined = [o for o, s in scored if s["decision"] == "paper_wait"]
    known = len(chosen) + len(declined)
    def metrics(samples):
        values = [o["net_r"] for o in samples]
        return {"outcomes": len(values),
                "mean_net_r": round(sum(values) / len(values), 5) if values else None,
                "net_r": round(sum(values), 5),
                "positive": sum(v > 0 for v in values)}
    return {
        "total": len(future), "scored": known,
        "paper_select": metrics(chosen), "paper_wait": metrics(declined),
        "all_recorded_trades": metrics(future),
        "missing_context": len(scored) - known,
        "scope": "observed_taken_trades_only",
        "comparison": "descriptive_not_counterfactual",
        "note": "Missing rejected setups prohibit claims of improved real-world performance."
    }

def train(rows, now):
    ordered = sorted(rows, key=lambda x: (x["closed_at"], x["trade_id"]))
    days = len({x["closed_day"] for x in ordered})
    if len(ordered) < MIN_OUTCOMES or days < MIN_DAYS:
        return None
    split = max(MIN_CONTEXT + 1, int(len(ordered) * .75))
    old = ordered[:split]
    holdout = ordered[split:]
    dev_weights, dev_updates = fit_weights(old)
    test = evaluate(dev_weights, holdout)
    full_weights, updates = fit_weights(ordered)
    artifact = {
        "version": VERSION, "policy_id": ordered[0]["policy_id"],
        "trained_through": ordered[-1]["closed_at"],
        "trained_at": feed.iso(now), "examples": len(ordered),
        "distinct_days": days, "weights": full_weights,
        "training_hash": digest([(x["policy_id"], x["trade_id"], x["closed_at"], x["net_r"]) for x in ordered]),
        "weight_hash": digest(full_weights),
    }
    history = {
        "status": "frozen_challenger_research",
        "training_examples": len(ordered), "training_days": days,
        "development_examples": len(old), "holdout_examples": len(holdout),
        "training_updates": updates, "development_updates": dev_updates,
        "nonzero_weights": sum(abs(v["q"]) > 1e-10 for v in full_weights.values()),
        "context_count": len(full_weights),
        "chronological_holdout": test, "weight_hash": artifact["weight_hash"],
        "training_hash": artifact["training_hash"],
        "automatic_promotion": False, "real_orders": False
    }
    return artifact, history

def prospective(artifact, frozen_at, outcomes):
    if digest(artifact["weights"]) != artifact["weight_hash"]:
        raise ValueError("FrozenWeightsChanged")
    frozen = parse(frozen_at)
    # Only evaluate trades opened after freeze, not old positions closed later.
    future = [x for x in outcomes if x["policy_id"] == artifact["policy_id"]
              and parse(x["opened_at"]) > frozen and
              parse(x["closed_at"]) > frozen]
    future = sorted(future, key=lambda x: (x["closed_at"], x["trade_id"]))
    days = len({x["closed_day"] for x in future})
    enough = len(future) >= FORWARD_OUTCOMES and days >= FORWARD_DAYS
    window = future[:FORWARD_OUTCOMES] if enough else future
    metrics = evaluate(artifact["weights"], window) if window else None
    return {
        "state": "review_required" if enough else "collecting_forward",
        "observations": len(future), "days": days,
        "required_observations": FORWARD_OUTCOMES, "required_days": FORWARD_DAYS,
        "frozen_weight_hash": artifact["weight_hash"],
        "evaluation": metrics, "evaluation_hash": digest([(x["trade_id"], x["closed_at"], x["net_r"]) for x in window]),
        "automatic_promotion": False, "real_orders": False,
        "note": "Forward outcomes are only selected-policy simulated fills. Manual research review is not live signal approval."
    }

def cohort_query(db, policy_id):
    return (db.table("broker_learning_cohorts").select("*")
            .eq("dataset", feed.dataset()).eq("symbol", engine.symbol())
            .eq("version", scope_version(policy_id)))

def shadow_vote(candidate):
    """Separate read-only vote; never modifies the existing selected paper policy.

    Can only score a proposal confirmed after a training freeze. Candidate
    source must provide the current model policy and entry-time context.
    """
    disabled = {"state": "collecting_challenger", "decision": "no_vote",
                "automatic_promotion": False, "real_orders": False}
    if (not feed.configured() or not engine.symbol() or
            not isinstance(candidate, dict) or not candidate.get("policy_id")):
        return disabled
    required = ("model", "side", "confirmed_at", "policy_id")
    if any(k not in candidate for k in required):
        return {**disabled, "state": "missing_entry_context"}
    proposal_time = parse(candidate["confirmed_at"])
    if proposal_time is None:
        return {**disabled, "state": "unknown_proposal_timestamp"}
    policy = candidate["policy_id"]
    row = (cohort_query(get_supabase(), policy).order(
        "frozen_at", desc=True).limit(1).execute().data or [])
    if not row:
        return disabled
    latest = row[0]
    artifact = latest["artifact"]
    frozen = parse(latest["frozen_at"])
    if (artifact.get("policy_id") != policy or frozen is None or
            digest(artifact["weights"]) != artifact["weight_hash"]):
        return {**disabled, "state": "frozen_artifact_invalid"}
    if proposal_time <= frozen:
        return {**disabled, "state": "proposal_not_after_freeze"}
    family = f"{candidate['model']}|{candidate['side']}|*"
    if family not in artifact["weights"]:
        return {**disabled, "state": "model_context_unseen"}
    item = {"model": candidate["model"], "side": candidate["side"],
            "regime": candidate.get("entry_regime") or "unclassified"}
    vote = score(artifact["weights"], item)
    return {
        "state": "frozen_shadow_scored" if vote["expected_net_r"] is not None else "insufficient_context",
        "decision": vote["decision"], "expected_observed_net_r": vote["expected_net_r"],
        "context_samples": vote["samples"], "context": vote["context"],
        "trained_at": latest["frozen_at"], "weight_hash": artifact["weight_hash"],
        "automatic_promotion": False, "real_orders": False,
        "note": "Learned only from previously selected virtual trades; research preference, not a calibrated probability or live-trading instruction."
    }


def journal(db, now):
    return (db.table("broker_paper_journal")
            .select("event_id,event_at,kind,payload")
            .eq("dataset", feed.dataset()).eq("symbol", engine.symbol())
            .in_("kind", ["closed", "coverage_unknown"])
            .lte("event_at", feed.iso(now))
            .order("event_at", desc=True).limit(MAX_EVENTS).execute().data or [])

def calculate(db, now, persist=False):
    rows = completed(journal(db, now), now)
    groups = defaultdict(list)
    for item in rows:
        groups[item["policy_id"]].append(item)
    policies = sorted(groups, key=lambda key: groups[key][-1]["closed_at"], reverse=True)[:MAX_POLICIES]
    out = []
    for policy in policies:
        observations = groups[policy]
        days = len({x["closed_day"] for x in observations})
        latest_rows = cohort_query(db, policy).order("frozen_at", desc=True).limit(1).execute().data or []
        latest = latest_rows[0] if latest_rows else None
        frozen = None
        progress = None
        if latest:
            frozen = latest["artifact"]
            progress = prospective(frozen, latest["frozen_at"], observations)
            if persist and latest.get("forward") is None and progress["state"] == "review_required":
                update = db.table("broker_learning_cohorts").update({
                    "forward": progress, "evaluated_at": feed.iso(now)
                }).eq("id", latest["id"]).is_("evaluated_at", "null").execute().data
                # Existing immutable forward record wins any concurrent race.
                if update:
                    latest["forward"] = progress
        new_count = (sum(x["closed_at"] > frozen["trained_through"] for x in observations)
                     if frozen else len(observations))
        enough = len(observations) >= MIN_OUTCOMES and days >= MIN_DAYS
        retrain_due = (enough and (not latest or
                       (new_count >= MIN_NEW_OUTCOMES and
                        now.date().isoformat() > latest["observation_date"])))
        action = "collecting_outcomes" if not enough else ("training_due" if retrain_due else "awaiting_new_outcomes")
        if persist and retrain_due:
            trained = train(observations, now)
            if trained:
                artifact, historical = trained
                if latest:
                    historical["previous_weight_hash"] = frozen["weight_hash"]
                    historical["new_outcomes"] = new_count
                    historical["weights_changed"] = artifact["weight_hash"] != frozen["weight_hash"]
                    historical["new_data"] = artifact["training_hash"] != frozen["training_hash"]
                record = {
                    "dataset": feed.dataset(), "symbol": engine.symbol(),
                    "version": scope_version(policy), "observation_date": now.date().isoformat(),
                    "frozen_at": feed.iso(now), "artifact": artifact, "historical": historical
                }
                db.table("broker_learning_cohorts").upsert(
                    record, on_conflict="dataset,symbol,version,observation_date",
                    ignore_duplicates=True).execute()
                persisted = cohort_query(db, policy).eq(
                    "observation_date", record["observation_date"]).limit(1).execute().data
                if not persisted or digest(persisted[0]["artifact"]["weights"]) != persisted[0]["artifact"]["weight_hash"]:
                    raise RuntimeError("FrozenChallengerPersistenceMismatch")
                latest = persisted[0]
                frozen = latest["artifact"]
                progress = prospective(frozen, latest["frozen_at"], observations)
                action = "frozen_training_verified"
        out.append({
            "policy_id": policy,
            "state": action, "observed_outcomes": len(observations),
            "distinct_days": days, "new_outcomes": new_count,
            "required_outcomes": MIN_OUTCOMES, "required_days": MIN_DAYS,
            "retrain_increment": MIN_NEW_OUTCOMES,
            "latest_frozen_at": latest["frozen_at"] if latest else None,
            "trained_examples": frozen["examples"] if frozen else 0,
            "training_hash": frozen["training_hash"] if frozen else None,
            "weight_hash": frozen["weight_hash"] if frozen else None,
            "historical": latest["historical"] if latest else None,
            "forward": latest.get("forward") if latest else None,
            "forward_progress": progress,
            "automatic_promotion": False
        })
    return {
        "version": VERSION, "state": "research_only" if out else "collecting_virtual_outcomes",
        "policies": out, "as_of": feed.iso(now), "source": "native_gold_paper_journal",
        "automatic_promotion": False, "real_orders": False,
        "methodology": (
            "Research Q adjustments from completed sampled virtual trades, kept separate per policy. "
            "Training uses chronological outcomes and a frozen 25% holdout; later "
            "trades must be OPENED after freezing to qualify as prospective evidence. "
            "No rejected-setup counterfactuals: diagnostic selection cannot certify real profitability. "
            "An eligible sample permits a research challenger, not live trading or signal promotion."
        )
    }

def report():
    if not feed.configured() or not engine.symbol():
        return {"version": VERSION, "state": "disabled", "policies": [],
                "automatic_promotion": False, "real_orders": False}
    return calculate(get_supabase(), feed.now(), False)

async def refresh():
    if not feed.configured() or not engine.symbol():
        return {"state": "disabled", "asset_errors": {}, "real_orders": False}
    async with LOCK:
        try:
            value = await asyncio.to_thread(calculate, get_supabase(), feed.now(), True)
            return {"state": value["state"], "policies": [
                {k: p[k] for k in ("policy_id", "state", "observed_outcomes", "new_outcomes",
                                   "trained_examples", "latest_frozen_at")}
                for p in value["policies"]], "asset_errors": {}, "real_orders": False}
        except Exception as exc:
            return {"state": "failed", "asset_errors": {"paper_adaptive_cycle": type(exc).__name__},
                    "real_orders": False}
