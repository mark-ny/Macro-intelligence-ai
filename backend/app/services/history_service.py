"""Version 2: fixed-session directional forecast evaluation (not executed trades)."""
import asyncio
from datetime import datetime, timedelta, timezone

from app.cache import clear_cache, ttl_cache
from app.database import get_supabase
from app.services.market_data_service import get_stored_bars

EVALUATION_HORIZON_DAYS = 5
EVALUATION_VERSION = 2
FLAT_THRESHOLD_PCT = 0.1


def grade_decision(bars: list[dict], decided_at: datetime, decision: str,
                   horizon_days: int = EVALUATION_HORIZON_DAYS,
                   as_of: datetime | None = None) -> dict | None:
    """Enter at first close strictly after prediction date; exit five sessions later.
    Exclude today's potentially unfinished candle. No fees or position sizing."""
    if horizon_days < 1:
        raise ValueError("horizon must be positive")
    if decision not in {"long", "short", "neutral"}:
        raise ValueError("unknown decision")
    today = (as_of or datetime.now(timezone.utc)).date().isoformat()
    date = decided_at.date().isoformat()
    eligible = sorted((b for b in bars if date < b["datetime"][:10] < today),
                      key=lambda b: b["datetime"])
    if len(eligible) <= horizon_days:
        return None
    entry, exit_bar = eligible[0], eligible[horizon_days]
    price, exit_price = float(entry["close"]), float(exit_bar["close"])
    if price <= 0 or exit_price <= 0:
        return None
    move = (exit_price - price) / price * 100
    pnl = move if decision == "long" else -move if decision == "short" else 0.0
    outcome = "neutral" if decision == "neutral" or abs(pnl) < FLAT_THRESHOLD_PCT else "win" if pnl > 0 else "loss"
    return {"outcome": outcome, "pnl_pct": round(pnl, 3),
            "entry_date": entry["datetime"][:10], "exit_date": exit_bar["datetime"][:10],
            "evaluation_version": EVALUATION_VERSION}


def _load_ungraded(supabase, cutoff):
    """Page through version-specific outcomes once, instead of one read per forecast."""
    graded = set()
    offset = 0
    while True:
        batch = (supabase.table("historical_outcomes").select("decision_id")
                 .eq("evaluation_version", EVALUATION_VERSION).order("decision_id")
                 .range(offset, offset + 499).execute().data)
        graded.update(row["decision_id"] for row in batch)
        if len(batch) < 500:
            break
        offset += 500

    pending = []
    offset = 0
    while True:
        batch = (supabase.table("ai_decisions").select("id,asset,decision,created_at")
                 .lte("created_at", cutoff).order("created_at").order("id")
                 .range(offset, offset + 499).execute().data)
        pending.extend(row for row in batch if row["id"] not in graded)
        if len(batch) < 500:
            return pending
        offset += 500


async def evaluate_pending_decisions(horizon_days: int = EVALUATION_HORIZON_DAYS) -> dict:
    supabase = get_supabase()
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=horizon_days)).isoformat()
    # Blocking history reads must not stall the live quote stream.
    pending = await asyncio.to_thread(_load_ungraded, supabase, cutoff)
    bars_by_asset = {}
    evaluated = 0
    for row in pending:
        asset = row["asset"]
        if asset not in bars_by_asset:
            bars_by_asset[asset] = await get_stored_bars(asset)
        decided_at = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        bars = bars_by_asset[asset]
        # Never substitute the earliest retained bar for a prediction older than our data.
        if not bars or bars[0]["datetime"][:10] > decided_at.date().isoformat():
            continue
        grade = grade_decision(bars, decided_at, row["decision"], horizon_days, now)
        if grade is None:
            continue
        await asyncio.to_thread(supabase.table("historical_outcomes").upsert(
            {"decision_id": row["id"], "asset": asset, **grade},
            on_conflict="decision_id,evaluation_version", ignore_duplicates=True).execute)
        await asyncio.to_thread(supabase.table("ai_decisions").update(
            {"outcome_evaluated": True}).eq("id", row["id"]).execute)
        evaluated += 1
    if evaluated:
        clear_cache()
    return {"evaluated": evaluated}


@ttl_cache(seconds=900)
async def get_outcomes(asset: str, limit: int = 20) -> list[dict]:
    supabase = get_supabase()
    result = (
        supabase.table("historical_outcomes")
        .select("*")
        .eq("asset", asset).eq("evaluation_version", EVALUATION_VERSION)
        .order("evaluated_at", desc=True)
        .limit(limit)
        .execute()
    )
    return result.data


@ttl_cache(seconds=900)
async def get_win_rate(asset: str) -> dict:
    supabase = get_supabase()
    counts = {}
    for outcome in ("win", "loss", "neutral"):
        result = (supabase.table("historical_outcomes").select("id", count="exact", head=True)
                  .eq("asset", asset).eq("evaluation_version", EVALUATION_VERSION)
                  .eq("outcome", outcome).execute())
        counts[outcome] = result.count or 0
    wins, losses, neutral = (counts[k] for k in ("win", "loss", "neutral"))
    total = wins + losses + neutral

    return {
        "asset": asset,
        "total": total,
        "wins": wins,
        "losses": losses,
        "neutral": neutral,
        "win_rate": round(wins / (wins + losses), 3) if (wins + losses) > 0 else None,
    }
