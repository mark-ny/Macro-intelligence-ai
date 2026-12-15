"""Isolated sampled-quote practice account; never a qualified signal source.

The account and journal are scoped to a derived dataset. No practice outcome
is imported into production validation, specialist or paper-feedback cohorts.
"""
from hashlib import sha256
from app.database import get_supabase
from app.services import tickerall_service as feed, gold_broker_paper as paper
from app.services import gold_paper_feedback as feedback

VERSION = "gold-isolated-practice-v1"


def scope():
    return {"dataset": sha256((feed.dataset() + "|" + VERSION).encode()).hexdigest(),
            "symbol": paper.learning.symbol()}


def table(db, name, key):
    return db.table(name).select("*").eq("dataset", key["dataset"]).eq("symbol", key["symbol"])


def load(db, key, create=False):
    rows = table(db, "broker_paper_state", key).limit(1).execute().data or []
    if rows or not create:
        return rows[0] if rows else None
    db.table("broker_paper_state").upsert(
        {**key, "state": paper.initial(), "paused": False},
        on_conflict="dataset,symbol", ignore_duplicates=True).execute()
    rows = table(db, "broker_paper_state", key).limit(1).execute().data or []
    return rows[0] if rows else None


def context_key(model, side, market_regime):
    if model not in feedback.MODELS or side not in (-1,1) or market_regime not in feedback.REGIMES[:4]:
        return None
    return f"{model}|{side}|{market_regime}"


def outcomes(db, key, now):
    rows = (table(db, "broker_paper_journal", key)
            .in_("kind", ["closed", "coverage_unknown"])
            .lte("event_at", feed.iso(now)).order("event_at", desc=True)
            .limit(feedback.MAX_ROWS).execute().data or [])
    return feedback.fit(rows, now, context_fn=context_key)


def select(candidates, learned):
    """Prefer less-observed contexts to collect evidence, not maximize confidence.
    Every candidate already passed technical, bid/ask and risk checks."""
    if not candidates:
        return None
    def rank(p):
        k = context_key(p.get("model"), p.get("side"), p.get("entry_regime"))
        bucket = learned.get("buckets", {}).get(k, {})
        n = bucket.get("n", 0)
        # Explore under-observed contexts first; after warmup, prefer observed net R.
        # This preference is confined to the practice account.
        if n < feedback.MIN_BUCKET:
            return (0, n, -p["net_rr"], p["model"])
        return (1, -bucket.get("net_r", 0.0) / n, -p["net_rr"], p["model"])
    return min(candidates, key=rank)


def advance(state, paused, quote, candidate, now):
    # Never accept a validation policy or specialist score from the main lane.
    raw = None
    if candidate:
        raw = {k: candidate[k] for k in
               ("model", "side", "stop", "target", "confirmed_at", "expires_at", "entry_regime")
               if k in candidate}
    result, stopped, event = paper.advance(state, paused, quote, raw, now)
    if event and event[1] == "opened":
        active = result["active"]
        active.update(policy_id=VERSION, entry_regime=raw.get("entry_regime"),
                      accuracy_gate=False, research_lane=VERSION)
        event = (event[0], event[1], active)
    return result, stopped, event


def tick(quote, candidates):
    """Atomic simulated account update. The primary pause also blocks practice."""
    from app.services import gold_practice_diagnostics as diagnostics
    primary = paper.load_state(False)
    if not primary:
        return [diagnostics.identify(p,"primary_account_missing") for p in candidates]
    db = get_supabase()
    key = scope()
    row = load(db, key, create=bool(candidates and not primary["paused"]))
    if not row:
        return [diagnostics.identify(p,"primary_paused" if primary["paused"] else "practice_account_missing") for p in candidates]
    now = feed.now()
    candidate = None
    if candidates and not row["state"]["active"] and not row["paused"] and not primary["paused"]:
        candidate = select(candidates, outcomes(db, key, now))
    state, paused, event = advance(row["state"], row["paused"] or primary["paused"], quote, candidate, now)
    # The primary admin pause is temporary, not a permanent practice risk latch.
    stopped = row["paused"] or (paused and not primary["paused"]) or bool(event and event[1] == "coverage_unknown")
    decisions=[]
    for p in candidates:
        if primary["paused"]:reason="primary_paused"
        elif row["paused"]:reason="practice_risk_paused"
        elif row["state"]["active"]:reason="existing_virtual_position"
        elif p is not candidate:reason="another_candidate_selected"
        elif event and event[1]=="opened":reason="virtual_entry_pending_commit"
        elif row["state"]["equity"]<=0 or row["state"]["equity"]<=row["state"]["day_start_equity"]*(1-paper.DAILY_LOSS):reason="daily_loss_or_equity_guard"
        elif now>=feed.parse(p["expires_at"]):reason="setup_expired"
        elif paper.setup_key(p)==row["state"]["last_setup"]:reason="duplicate_setup"
        elif paper.risk_fraction(row["state"],p)<=0:reason="drawdown_risk_guard"
        else:reason=diagnostics.quote_reason(p,quote,now) or "execution_revalidation_or_size_rejected"
        decisions.append(diagnostics.identify(p,reason))
    if state == row["state"] and stopped == row["paused"]:
        return decisions
    eid, kind, payload = event if event else (None, None, None)
    committed=db.rpc("commit_broker_paper", {
        "p_dataset": key["dataset"], "p_symbol": key["symbol"],
        "p_revision": row["revision"], "p_state": state, "p_paused": stopped,
        "p_event_id": eid, "p_kind": kind, "p_payload": payload
    }).execute().data is True
    for item in decisions:
        if item["reason"]=="virtual_entry_pending_commit":
            item["reason"]="virtual_entry_recorded" if committed else "concurrent_state_update_rejected"
    # Only diagnostics, never an event for the alert delivery pipeline.
    return decisions


def report():
    if not feed.configured() or not paper.learning.symbol():
        return {"state": "disabled", "real_orders": False, "alert_eligible": False}
    db = get_supabase()
    key = scope()
    row = load(db, key)
    learned = outcomes(db, key, feed.now())
    from app.services import gold_practice_diagnostics as diagnostics
    return {"diagnostics": diagnostics.report(), "state": "risk_paused" if row and row["paused"] else "collecting_practice",
            "account": row["state"] if row else paper.initial(),
            "feedback": learned, "version": VERSION,
            "updated_at": row.get("updated_at") if row else None,
            "real_orders": False, "alert_eligible": False, "automatic_promotion": False,
            "note": "Separate sampled-quote research only; outcomes never count toward qualified signals."}
