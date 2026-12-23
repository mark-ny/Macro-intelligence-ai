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


def load(db, key, create=False, *, initial=paper.initial):
    rows = table(db, "broker_paper_state", key).limit(1).execute().data or []
    if rows or not create:
        return rows[0] if rows else None
    db.table("broker_paper_state").upsert(
        {**key, "state": initial(), "paused": False},
        on_conflict="dataset,symbol", ignore_duplicates=True).execute()
    rows = table(db, "broker_paper_state", key).limit(1).execute().data or []
    return rows[0] if rows else None


def context_key(model, side, market_regime):
    if model not in feedback.MODELS or side not in (-1,1) or market_regime not in feedback.REGIMES[:4]:
        return None
    return f"{model}|{side}|{market_regime}"


def outcome_rows(db, key, now):
    rows = (table(db, "broker_paper_journal", key)
            .in_("kind", ["closed", "coverage_unknown"])
            .lte("event_at", feed.iso(now)).order("event_at", desc=True)
            .limit(feedback.MAX_ROWS).execute().data or [])
    return rows


def fit_practice(rows, now, *, version=VERSION):
    """Keep pooled exploration counts, but isolate entry-session performance."""
    from app.services.gold_session_specialists import session
    grouped = {}
    seen = set()
    for row in rows[:feedback.MAX_ROWS]:
        payload = row.get("payload") or {}
        if payload.get("policy_id") != version or not payload.get("id") or payload["id"] in seen:
            continue
        try:
            at = feed.parse(payload["opened_at"])
            if at >= now or feed.parse(row["event_at"]) > now:
                continue
        except (KeyError, TypeError, ValueError, AttributeError, feed.FeedError):
            continue
        seen.add(payload["id"])
        grouped.setdefault(session(at), []).append(row)
    result = feedback.fit([r for group in grouped.values() for r in group], now, context_fn=context_key)
    result["sessions"] = {name: feedback.fit(group, now, context_fn=context_key)["buckets"]
                          for name, group in grouped.items()}
    return result


def outcomes(db, key, now):
    return fit_practice(outcome_rows(db,key,now),now)


def latest_gap(db,key):
    rows=(table(db,"broker_paper_journal",key).in_("kind",["closed","coverage_unknown"])
          .order("event_at",desc=True).limit(1).execute().data or [])
    return rows[0] if rows else None


def select(candidates, learned, entry_time=None):
    """Prefer less-observed contexts to collect evidence, not maximize confidence.
    Every candidate already passed technical, bid/ask and risk checks."""
    if not candidates:
        return None
    # Explore underrepresented strategies before repeated use of a single
    # winning model. Unknown outcomes are not counted as training examples.
    from app.services.gold_session_specialists import session
    local = (learned.get("sessions", {}).get(session(entry_time), {})
             if entry_time is not None else learned.get("buckets", {}))
    totals={}
    for name,bucket in learned.get("buckets",{}).items():
        model=name.split("|",1)[0]
        totals[model]=totals.get(model,0)+bucket.get("n",0)
    def rank(p):
        k = context_key(p.get("model"), p.get("side"), p.get("entry_regime"))
        bucket = local.get(k, {})
        n = bucket.get("n", 0)
        # Explore under-observed contexts first; after warmup, prefer observed net R.
        # This preference is confined to the practice account.
        if n < feedback.MIN_BUCKET:
            return (0, n, totals.get(p["model"],0), -p["net_rr"], p["model"])
        return (1, -bucket.get("net_r", 0.0) / n, totals.get(p["model"],0), -p["net_rr"], p["model"])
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
        from app.services.gold_session_specialists import session
        active.update(entry_session=session(feed.parse(active["opened_at"])), policy_id=VERSION, entry_regime=raw.get("entry_regime"),
                      accuracy_gate=False, research_lane=VERSION)
        for key in ("path_basis", "confirmation_bar", "timeframe_votes"):
            if key in candidate:
                active[key] = candidate[key]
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
    from copy import deepcopy
    from app.services import gold_practice_recovery as recovery,broker_session_calendar as calendar
    current=deepcopy(row["state"])
    day=now.date().isoformat()
    if current.get("unknown_risk_day")!=day:
        current.update(unknown_risk_day=day,unknown_today=0)
    # Initialize an audit of legacy unresolved outcomes once; no changes to equity.
    if "unknown_risk_reserve" not in current:
        unknown_rows=(table(db,"broker_paper_journal",key).eq("kind","coverage_unknown")
            .order("event_at",desc=True).limit(feedback.MAX_ROWS).execute().data or [])
        current["unknown_risk_reserve"]=sum(max(0.,float((x.get("payload") or {}).get("risk_usd") or 0.)) for x in unknown_rows)
        current["unknown_today"]=sum(feed.parse(x["event_at"]).date().isoformat()==day for x in unknown_rows)
    learned=current.get("practice_feedback")
    if learned is None or "sessions" not in learned:
        learned=outcomes(db,key,now)
        current["practice_feedback"]=learned
    candidate=None
    resumed=False
    if row["paused"]:
        current,resumed=recovery.recover(current,latest_gap(db,key),quote,now,
            calendar.status(paper.learning.symbol(),now)["state"],primary["paused"])
    risk_equity=current["equity"]-current["unknown_risk_reserve"]
    risk_block=(risk_equity<=current["day_start_equity"]*(1-paper.DAILY_LOSS)
                or paper.risk_fraction({**current,"equity":risk_equity},{})<=0
                or current["unknown_today"]>=recovery.MAX_UNKNOWN_DAY)
    if candidates and not current["active"] and not row["paused"] and not primary["paused"] and not risk_block:
        candidate=select(candidates, learned, feed.parse(quote["timestamp"]) if paper.quote_valid(quote, now) else now)
    # Database reads can outlast a quote or a stream reconnect.
    now = feed.now()
    path_failure = None
    if candidate and candidate.get("path_basis") == "sampled_native_ask":
        path_failure = diagnostics.sampled_path_reason(candidate, now)
    state,paused,event=advance(current,(row["paused"] and not resumed) or primary["paused"],quote,None if path_failure else candidate,now)
    # A recovery tick never opens a position. Primary pause remains authoritative.
    stopped=(row["paused"] and not resumed) or (paused and not primary["paused"]) or risk_block
    if risk_block and not state.get("active"):
        state["pause_reason"]="risk_limit_requires_review"
    if event and event[1]=="coverage_unknown":
        state["unknown_risk_reserve"]+=max(0.,float(event[2].get("risk_usd") or 0.))
        state["unknown_today"]+=1
        state["pause_reason"]="quote_coverage_gap"
        state["recovery"]={"state":"waiting_for_healthy_quotes","count":0}
        stopped=True
    elif stopped and not row["paused"] and not state.get("pause_reason"):
        state["pause_reason"]="risk_limit_requires_review"
    if event and event[1] in ("closed","coverage_unknown"):
        eid,kind,payload=event
        # Fit on the exact new outcome and previous journal before atomic commit.
        # The snapshot and outcome become durable together, or neither does.
        rows=[{"event_id":eid,"event_at":feed.iso(now),"kind":kind,"payload":payload},*outcome_rows(db,key,now)]
        state["practice_feedback"]=fit_practice(rows, now)
    decisions=[]
    for p in candidates:
        if primary["paused"]:reason="primary_paused"
        elif row["paused"]:reason="quote_recovery_completed" if resumed else "practice_risk_paused"
        elif risk_block:reason="unknown_risk_reserve_or_account_limit"
        elif row["state"]["active"]:reason="existing_virtual_position"
        elif p is not candidate:reason="another_candidate_selected"
        elif path_failure:reason=path_failure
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
    learned = (row or {}).get("state",{}).get("practice_feedback") or outcomes(db, key, feed.now())
    from app.services import gold_practice_diagnostics as diagnostics
    return {"diagnostics": diagnostics.report(), "state": "risk_paused" if row and row["paused"] else "collecting_practice",
            "account": row["state"] if row else paper.initial(),
            "feedback": learned, "version": VERSION,
            "updated_at": row.get("updated_at") if row else None,
            "real_orders": False, "alert_eligible": False, "automatic_promotion": False,
            "note": "Separate sampled-quote research only; outcomes never count toward qualified signals."}
