"""Independent Gold simulations. No access to execution, alerts or policy selection."""
import asyncio
from datetime import timedelta
from hashlib import sha256

import httpx
import numpy as np

from app.database import get_supabase
from app.services import gold_broker_learning as native, gold_tick_history as ticks
from app.services import gold_exploratory_research as simulator, tickerall_service as feed
from app.services.continuous_learning_service import digest
from app.services.intraday_models_service import clean, complete_buckets

VERSION = "gold-offline-v1"
SOURCES = ("broker", "sampled_bid", "twelve_data")
STEP = timedelta(minutes=15)
TEST = 48
ROUNDS = 3
LOCK = asyncio.Lock()
STATUS = {}
REPAIR = {}
TRANSIENT = {"HistoryUnavailable503", "HistoryBusy503", "HistoryTimeout503",
             "HistoryTimeout504", "HistoryUnreachable503", "HistoryBrokerUnreachable503"}


def read(source, limit=480):
    symbol = native.symbol()
    if source == "broker":
        return native.read("M15", limit)
    if source == "sampled_bid":
        return ticks.read(symbol, "M15", limit)
    if source != "twelve_data":
        raise ValueError("UnknownGoldSource")
    rows = (get_supabase().table("intraday_prices").select("bar_start,open,high,low,close")
            .eq("asset", "XAUUSD").order("bar_start", desc=True).limit(limit).execute().data or [])
    return clean(rows, feed.now())


def fresh(bars, at):
    if len(bars) < 4:
        return False
    t = [feed.parse(b["datetime"]) for b in bars[-4:]]
    return (all(b-a == STEP for a, b in zip(t, t[1:]))
            and STEP <= at-t[-1] <= 3*STEP)


def scope(source):
    # Even native offline experiments live outside the qualified evidence namespace.
    return {"dataset": sha256((feed.dataset()+"|"+VERSION+"|"+source).encode()).hexdigest(),
            "symbol": native.symbol(), "version": VERSION+"-"+source}


def query(source):
    q = native.scoped("broker_learning_cohorts").select("*")
    for k, v in scope(source).items():
        q = q.eq(k, v)
    return q.order("frozen_at", desc=True)


def features(bars):
    # Every timeframe comes from the same completed M15 series.
    return native.features({"M15": bars, "H1": complete_buckets(bars, 60),
                            "H4": complete_buckets(bars, 240)})


def step(bars, prior=None):
    """Precommit three training rounds. Inspect the last 48 bars only once."""
    split = len(bars)-TEST
    if split < 144:
        return None
    train = bars[:split]
    fingerprint = digest(train)
    weights = None
    rounds = 0
    if prior:
        if prior["train_hash"] != fingerprint or digest(prior["q"]) != prior["weight_hash"]:
            raise ValueError("OfflineSnapshotMismatch")
        rounds = prior["rounds"]
        if rounds >= ROUNDS:
            return None
        weights = prior["q"]
    data = features(train)
    if sum(s is not None for s in data[2]) < 30:
        return None
    q, audit = simulator.train(data, train, weights)
    artifact = {"train_hash": fingerprint, "rounds": rounds+1, "q": q.tolist(),
                "weight_hash": digest(q.tolist()), "bars": bars}
    metrics = {"state": "replaying", "rounds": rounds+1, "training_bars": split,
               "trained_through": train[-1]["datetime"], "updates_this_round": audit["updates"],
               "real_orders": False, "automatic_promotion": False}
    if rounds+1 == ROUNDS:
        metrics["holdout"] = score(bars, q, split)
        metrics["state"] = "historical_review"
    return artifact, metrics


def score(bars, weights, start):
    data = features(bars)
    result = simulator.assess(data, bars, weights, start, len(bars))
    result.update(start=bars[start]["datetime"], end=bars[-1]["datetime"])
    if result["decision_counts"].get("coverage_gap") or not result["exposed_steps"]:
        result["state"] = "insufficient_evidence"
    return result


def cycle(source, bars, now):
    latest = (query(source).limit(1).execute().data or [None])[0]
    table = "broker_learning_cohorts"
    if latest:
        a = latest["artifact"]
        if digest(a["q"]) != a["weight_hash"] or digest(a["bars"]) != a["input_hash"]:
            raise ValueError("OfflineArtifactInvalid")
        if a["rounds"] < ROUNDS:
            if now-feed.parse(a["checkpoint"]) < STEP:
                return latest["historical"]
            artifact, metrics = step(a["bars"], a)
            artifact.update(input_hash=a["input_hash"], checkpoint=feed.iso(now))
            update = {"artifact": artifact, "historical": metrics}
            if artifact["rounds"] == ROUNDS:
                update["frozen_at"] = feed.iso(feed.now())
            (native.scoped(table).update(update).eq("id", latest["id"])
             .eq("artifact->>checkpoint", a["checkpoint"]).execute())
            return metrics
        result = latest.get("forward")
        if result is None:
            frozen = feed.parse(latest["frozen_at"])
            future = [b for b in bars if feed.parse(b["datetime"]) > frozen]
            if len(future) < TEST:
                return {**latest["historical"], "forward_bars": len(future)}
            start = bars.index(future[0])
            if start < 80 or feed.parse(bars[start-1]["datetime"]) + STEP < frozen-STEP:
                # Do not silently move a missed test window to newer prices.
                result = {"state": "insufficient_context", "real_orders": False}
            else:
                result = score(bars[:start+TEST], np.asarray(a["q"]), start)
            (native.scoped(table).update({"forward": result, "evaluated_at": feed.iso(now)})
             .eq("id", latest["id"]).is_("evaluated_at", "null").execute())
        if latest["observation_date"] == now.date().isoformat() or not bars or (
                feed.parse(bars[-1]["datetime"]) <= feed.parse(a["bars"][-1]["datetime"])):
            return {**latest["historical"], "forward": result}
    trained = step(bars)
    if not trained:
        return {"state": "collecting_history"}
    artifact, metrics = trained
    artifact.update(input_hash=digest(bars), checkpoint=feed.iso(now))
    native.scoped(table).upsert({
        **scope(source), "observation_date": now.date().isoformat(), "frozen_at": feed.iso(now),
        "artifact": artifact, "historical": metrics
    }, on_conflict="dataset,symbol,version,observation_date", ignore_duplicates=True).execute()
    return metrics


async def backup(at):
    # Reuse the existing atomic per-slot quota. No extra paid provider or alert scans.
    from app.services import fast_scan_service as scanner
    settings = feed.get_settings()
    if not (settings.fast_scan_enabled and settings.twelvedata_api_key and at.weekday() < 5):
        return "stored_only"
    async with httpx.AsyncClient(timeout=18, follow_redirects=False) as client:
        return await scanner.fetch_claim("XAUUSD", "15min", at, client)


async def refresh():
    global STATUS
    if not feed.configured() or not native.symbol():
        return {}
    async with LOCK:
        report = {}
        for source in SOURCES:
            try:
                bars = await asyncio.to_thread(read, source)
                at = feed.now()
                fetch_state = None
                if source == "twelve_data" and not report.get("broker", {}).get("fresh") and not fresh(bars, at):
                    try:
                        fetch_state = await backup(at)
                        if fetch_state == "ok":
                            bars = await asyncio.to_thread(read, source)
                    except Exception as exc:
                        fetch_state = type(exc).__name__
                row = {"latest": bars[-1]["datetime"] if bars else None, "fresh": fresh(bars, at),
                       "bars": len(bars), "fetch": fetch_state}
                report[source] = row
                row.update(await asyncio.to_thread(cycle, source, bars, at))
            except Exception as exc:
                report.setdefault(source, {})["state"] = "unavailable"
                report[source]["issue"] = type(exc).__name__
        STATUS = report
        return report


async def loop():
    while True:
        try:
            await refresh()
        except Exception as exc:
            STATUS["worker"] = {"state": type(exc).__name__}
        await asyncio.sleep(900)


def report():
    return {"sources": STATUS, "ticks": ticks.history.status(), "repair": REPAIR,
            "real_orders": False, "automatic_promotion": False}


def fallback(result, sources, now):
    """Limit degraded operation to a verified isolated history outage."""
    error = (result.get("asset_errors") or {}).get("tickerall")
    recovery = result.get("recovery") or {}
    if error == "HistoryRetryPending":
        error = recovery.get("history_last_error")
    if (error not in TRANSIENT or recovery.get("state") != "connected"
            or set(result.get("asset_errors") or {}) != {"tickerall"}
            or result.get("health_history") == "persistence_unavailable"):
        return None
    for name in ("sampled_bid", "twelve_data"):
        lane = sources.get(name, {})
        if (lane.get("fresh") and lane.get("latest") and lane.get("state") != "unavailable"
                and STEP <= now-feed.parse(lane["latest"]) <= 3*STEP):
            return {"state": "degraded", "source": name, "last_m15": lane["latest"],
                    "history_issue": error, "real_orders": False, "automatic_promotion": False}
    return None


async def repair_once(slot):
    """Use stored native gaps as the persistent work list, even after restarts."""
    if not feed.get_settings().tickerall_history_enabled:
        return {"state": "disabled"}
    if feed.LOCK.locked() or feed.history_remaining() or feed.retry_remaining() or feed.read_retry_remaining():
        return {"state": "backoff"}
    at = feed.now()
    last = await asyncio.to_thread(native.read, "M5", 1)
    from app.services import broker_session_calendar as calendar
    session = calendar.status(native.symbol(), at)["state"]
    if session in ("reviewed_closed", "review_required"):
        return {"state": "session_unavailable"}
    if not last:
        return {"state": "awaiting_native_m5"}
    age = at-feed.parse(last[-1]["datetime"])
    if age < timedelta(minutes=5):
        return {"state": "awaiting_native_m5"}
    if age >= timedelta(minutes=10):
        # Internal gap repair needs a newer candle on the far side. Rebuild
        # that edge first, without depending on a successful live M5 scan.
        if session != "reviewed_open" and (at.weekday() >= 5 or not 2 <= at.hour < 20):
            return {"state": "session_unavailable"}
        frame = ("M5", "M15", "M5", "H1", "M5", "M15", "M5", "H4")[slot % 8]
        try:
            result = await feed.recover_recent_tail(native.symbol(), frame, hours=feed.FRAMES[frame]*6/3600)
        except feed.FeedError as exc:
            issue = str(exc)
            return {"timeframe": frame, "state": "tail_pending",
                    "issue": issue if issue in TRANSIENT else "native_read_failed"}
        return {"timeframe": frame, "state": result["state"], "count": result["count"],
                "issue": result["asset_errors"].get("tickerall")}
    # One bounded request per quarter. Rotate older holes to avoid starving them.
    frames = ("M5", "M15", "M5", "H1", "M15", "H4", "M5", "M30")
    frame = frames[slot % len(frames)]
    cycle_id = slot // len(frames)
    result = await feed.repair_recent_gap(native.symbol(), frame, cycle_id//2, newest=cycle_id%2 == 0)
    return {"timeframe": frame, **{k: result.get(k) for k in
            ("state", "recovered_intervals", "expected_intervals", "gap_start", "gap_end")}}


async def repair_loop():
    global REPAIR
    previous = None
    while True:
        await asyncio.sleep(60)
        now = feed.now()
        slot = int(now.timestamp())//900
        # Leave the first part of the M5 slot to the live collector.
        if previous == slot or not 60 <= int(now.timestamp()) % 300 < 120:
            continue
        try:
            result = await repair_once(slot)
            if result["state"] not in ("backoff", "awaiting_native_m5"):
                previous = slot
        except Exception as exc:
            previous = slot
            result = {"state": "retry_next_slot", "issue": type(exc).__name__}
        REPAIR = {**result, "checked_at": feed.iso(now)}
