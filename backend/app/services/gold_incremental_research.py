"""Small, warm-start Gold research cohorts; never selected by signal validation."""
import asyncio
from datetime import timedelta
import numpy as np
from app.services import gold_broker_learning as engine, native_retention as retention
from app.services import tickerall_service as feed, gold_alignment_research as alignment
from app.services.continuous_learning_service import digest
from app.services.intraday_learning_service import SHAPE

VERSION = "gold-incremental-research-v1"
MIN_NEW = 24
FORWARD = 48
LOCK = asyncio.Lock()


def query():
    return (engine.scoped("broker_learning_cohorts").select("*")
            .eq("dataset", feed.dataset()).eq("symbol", engine.symbol())
            .eq("version", VERSION).order("frozen_at", desc=True))


def freeze(frames, prior):
    if not prior or not frames["M15"]:
        return None
    p = prior["artifact"]
    expected=p.get("weight_hash") or prior.get("historical",{}).get("learning_audit",{}).get("incumbent_weight_hash")
    if expected and digest(p["q"]) != expected:
        raise ValueError("PriorWeightHashMismatch")
    result = retention.fit(frames, engine.features, prior, min_new=MIN_NEW)
    if not result:
        return None
    artifact = {**result, "prior_q": p["q"], "context": {
        "M15": frames["M15"][-160:], "H1": frames["H1"][-80:], "H4": frames["H4"][-40:]}}
    historical = {"state": "frozen_research_only", "training": result["training"],
                  "weight_hash": result["weight_hash"], "prior_hash": result["prior_hash"],
                  "weights_changed": result["weight_hash"] != result["prior_hash"],
                  "trained_through": result["trained_through"], "required_new_transitions": MIN_NEW,
                  "automatic_promotion": False, "real_orders": False}
    if len(frames["M15"]) >= 240:
        data = engine.features(frames)
        if sum(s is not None for s in data[2]) >= 100:
            pair = alignment.freeze(data, frames["M15"])
            artifact["alignment_pair"] = pair
            historical["alignment_pair"] = {"version": alignment.VERSION, "hash": pair["hash"]}
    return artifact, historical


def evaluate(row):
    a = row["artifact"]
    if digest(a["q"]) != a["weight_hash"] or digest(a["prior_q"]) != a["prior_hash"]:
        raise ValueError("FrozenWeightHashMismatch")
    frames = {}
    for frame, ctx in a["context"].items():
        frames[frame] = ctx + engine.read(frame, 600, ctx[-1]["datetime"], True)
    bars = frames["M15"]
    start = next((i for i,b in enumerate(bars) if feed.parse(b["datetime"]) > feed.parse(row["frozen_at"])),len(bars))
    if len(bars)-start < FORWARD:
        return None
    end = start+FORWARD
    frames["M15"] = bars[:end]
    data = engine.features(frames)
    results = []
    for key in ("q", "prior_q"):
        q = np.asarray(a[key], dtype=float)
        if q.shape != SHAPE or not np.isfinite(q).all():
            raise ValueError("InvalidFrozenWeights")
        score = engine.evaluate(data, frames["M15"], q, start, end)
        score["decision_counts"] = alignment.abstentions(data, start, end, q)
        results.append(score)
    candidate, prior = results
    report = {"state": "diagnostic_only", "candidate": candidate, "prior": prior,
            "bars": FORWARD, "start": bars[start]["datetime"], "end": bars[end-1]["datetime"],
            "evaluation_hash": digest(bars[start:end]), "weight_hash": a["weight_hash"],
            "automatic_promotion": False, "real_orders": False}

    # Previously frozen cohorts finish without retrofitting new policies.
    if "alignment_pair" in a:
        report["alignment_pair"] = alignment.compare(a["alignment_pair"], data, bars, start, end)
    return report


def run():
    now = feed.now()
    latest = (query().limit(1).execute().data or [None])[0]
    if latest and latest["forward"] is None:
        result = evaluate(latest)
        if result is None:
            return {"state": "collecting_forward", "required": FORWARD, "asset_errors": {}}
        engine.scoped("broker_learning_cohorts").update({"forward": result, "evaluated_at": feed.iso(now)}).eq("id", latest["id"]).is_("evaluated_at","null").execute()
    if latest and latest["observation_date"] == now.date().isoformat():
        return {"state": "daily_cohort_already_frozen", "asset_errors": {}}
    prior = latest or (engine.cohorts().limit(1).execute().data or [None])[0]
    frames = engine.load(480)
    # Preserve causal context, require fresh completed bars and nonempty higher frames.
    if not prior or not all(frames.values()) or now-feed.parse(frames["M15"][-1]["datetime"])>timedelta(minutes=30):
        return {"state": "awaiting_fresh_data", "asset_errors": {}}
    trained = freeze(frames, prior)
    if not trained:
        return {"state": "collecting_new_transitions", "required": MIN_NEW, "asset_errors": {}}
    artifact,historical = trained
    from app.services import gold_practice_diagnostics as diagnostics, gold_rejection_review as rejection
    # A delayed M5 read must not block the independent M15 research cycle.
    try:
        five = engine.read("M5", 320)
        historical["confirmation_replay"] = diagnostics.confirmation_replay(frames["M15"], five)
        historical["rejected_setups"] = rejection.recent(five, diagnostics.VERSION)
    except Exception as exc:
        key = "rejected_setups" if "confirmation_replay" in historical else "confirmation_replay"
        historical[key] = {"state": "unavailable", "error": type(exc).__name__}
    record = {"dataset": feed.dataset(), "symbol": engine.symbol(), "version": VERSION,
              "observation_date": now.date().isoformat(), "frozen_at": feed.iso(feed.now()),
              "artifact": artifact, "historical": historical}
    engine.scoped("broker_learning_cohorts").upsert(record,on_conflict="dataset,symbol,version,observation_date",ignore_duplicates=True).execute()
    saved = (query().eq("observation_date",record["observation_date"]).limit(1).execute().data or [None])[0]
    if not saved or digest(saved["artifact"]["q"]) != saved["artifact"]["weight_hash"]:
        raise RuntimeError("IncrementalPersistenceMismatch")
    return {"state":"frozen_verified", "training":saved["historical"],"asset_errors":{}}


async def refresh():
    if not feed.configured() or not engine.symbol():
        return {"state":"disabled","asset_errors":{}}
    async with LOCK:
        try:
            return await asyncio.to_thread(run)
        except Exception as exc:
            return {"state":"failed","asset_errors":{"incremental_gold":type(exc).__name__}}


def report():
    rows = query().limit(5).execute().data or []
    return {"version":VERSION,"min_new_transitions":MIN_NEW,"forward_bars":FORWARD,
            "history":[{k:r[k] for k in ("observation_date","frozen_at","historical","forward")} for r in rows],
            "automatic_promotion":False,"real_orders":False}
