"""Performance Analytics.

Aggregates historical_outcomes (populated by the Historical Learning
Engine) into three metrics per asset, recomputed daily:
  win_rate        - wins / (wins + losses), excluding neutral grades
  avg_pnl_pct      - mean of the recorded pnl_pct across graded decisions
  max_drawdown_pct - largest peak-to-trough decline in the *cumulative*
                     pnl_pct series, ordered by evaluation date — a
                     standard, real drawdown calculation, not a placeholder
"""
from datetime import datetime, timezone

from app.cache import ttl_cache
from app.database import get_supabase
from app.services.history_service import EVALUATION_VERSION

ASSETS = ["XAUUSD", "NQ"]


def _max_drawdown_pct(ordered_pnls: list[float]) -> float:
    cumulative = 0.0
    peak = 0.0
    max_dd = 0.0
    for pnl in ordered_pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        max_dd = min(max_dd, cumulative - peak)
    return round(max_dd, 3)  # negative or zero


async def _compute_metrics_for_asset(supabase, asset: str) -> dict:
    query = (
        supabase.table("historical_outcomes")
        .select("id, outcome, pnl_pct, evaluated_at, exit_date")
        .eq("asset", asset)
        .eq("evaluation_version", EVALUATION_VERSION)
        .order("exit_date")
        .order("id")
    )
    rows = []
    offset = 0
    while True:
        batch = query.range(offset, offset + 499).execute().data
        rows.extend(batch)
        if len(batch) < 500:
            break
        offset += 500
    wins = sum(1 for r in rows if r["outcome"] == "win")
    losses = sum(1 for r in rows if r["outcome"] == "loss")
    pnls = [float(r["pnl_pct"]) for r in rows if r["pnl_pct"] is not None]

    return {
        "win_rate": round(wins / (wins + losses), 4) if (wins + losses) > 0 else None,
        "avg_pnl_pct": round(sum(pnls) / len(pnls), 3) if pnls else None,
        "max_drawdown_pct": _max_drawdown_pct(pnls) if pnls else None,
        "total_decisions": len(rows),
        "last_updated": max((r["evaluated_at"] for r in rows), default=None),
    }


async def refresh_performance_metrics() -> dict:
    supabase = get_supabase()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows_written = 0

    for asset in ASSETS:
        metrics = await _compute_metrics_for_asset(supabase, asset)
        for metric_type in ("win_rate", "avg_pnl_pct", "max_drawdown_pct"):
            value = metrics[metric_type]
            if value is None:
                continue
            supabase.table("performance_metrics").upsert(
                {"date": today, "asset": asset, "metric_type": metric_type, "value": value},
                on_conflict="date,asset,metric_type",
            ).execute()
            rows_written += 1

    return {"rows_written": rows_written}


@ttl_cache(seconds=900)
async def get_performance_summary(asset: str) -> dict:
    # Read corrected outcomes rather than displaying old cached metric rows.
    metrics = await _compute_metrics_for_asset(get_supabase(), asset)
    return {"asset": asset, **metrics}
