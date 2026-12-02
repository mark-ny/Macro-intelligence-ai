"""Prospective shadow-model research, not a replacement for the production signal.

One immutable forecast per completed daily bar. Both candidate and baseline
are graded on the same later closes. No retroactive training or promotion.
"""
from datetime import datetime, timezone
from math import isfinite
from app.cache import clear_cache, ttl_cache
from app.database import get_supabase
from app.services import ai_decision_service, macro_indicators_service
from app.services.history_service import grade_decision
from app.services.market_data_service import ASSET_SYMBOLS, get_stored_bars, resample_bars
from app.services.intermediate_service import _bias_from_bars

MODEL = "macro-ict-shadow-v1"
WEIGHTS = {
    "XAUUSD": {"real_yields": 2, "volatility": 0, "credit": 0, "dollar": 2, "daily": 2, "weekly": 1, "monthly": 1},
    "NQ": {"real_yields": 2, "volatility": 1, "credit": 1, "dollar": 1, "daily": 2, "weekly": 1, "monthly": 1},
}

def macro_direction(indicator: dict | None, threshold: float) -> int | None:
    if not indicator or indicator.get("state") != "recent":
        return None
    change = indicator.get("change")
    if change is None or not isfinite(float(change)):
        return None
    return -1 if change > threshold else 1 if change < -threshold else 0

def score_factors(asset: str, factors: dict, fresh_market: bool) -> dict:
    weights = WEIGHTS[asset]
    active = {key: weight for key, weight in weights.items() if weight > 0}
    valid = {key: factors.get(key) for key in active if factors.get(key) in (-1, 0, 1)}
    total = sum(active.values())
    coverage = sum(active[k] for k in valid) / total
    score = sum(active[k] * v for k, v in valid.items()) / total
    eligible = fresh_market and coverage >= 0.65 and valid.get("daily") is not None
    decision = "long" if eligible and score >= 0.30 else "short" if eligible and score <= -0.30 else "neutral"
    return {"decision": decision, "score": round(score, 4), "coverage": round(coverage, 4)}

def completed_bars(bars: list[dict], now: datetime) -> list[dict]:
    return sorted((b for b in bars if b["datetime"][:10] < now.date().isoformat()), key=lambda b: b["datetime"])

async def refresh_research() -> dict:
    db = get_supabase()
    now = datetime.now(timezone.utc)
    macro = {i["series"]: i for i in (await macro_indicators_service.get_indicators())["indicators"]}
    stored = 0
    evaluated = 0
    errors = {}
    for asset in ASSET_SYMBOLS:
        try:
            bars = completed_bars(await get_stored_bars(asset), now)
            if not bars:
                raise ValueError("No completed bars")
            observation = bars[-1]["datetime"][:10]
            fresh = (now.date() - datetime.fromisoformat(observation).date()).days <= 7
            if fresh:
                baseline = await ai_decision_service.get_latest_decision(asset)
                if not baseline or baseline["created_at"][:10] != now.date().isoformat():
                    raise ValueError("Missing current baseline")
                dollar = (baseline.get("contributing_factors") or {}).get("dxy_trend")
                factors = {
                    "real_yields": macro_direction(macro.get("DFII10"), 0.10),
                    "volatility": macro_direction(macro.get("VIXCLS"), 2.0),
                    "credit": macro_direction(macro.get("BAMLH0A0HYM2"), 0.15),
                    "dollar": {"up": -1, "down": 1, "flat": 0}.get(dollar),
                }
                for name, period in (("daily","1D"),("weekly","1W"),("monthly","1M")):
                    tf_bars = resample_bars(bars, period)
                    if period != "1D":
                        # Last group may be incomplete, so use only prior periods.
                        tf_bars = tf_bars[:-1]
                    direction = _bias_from_bars(tf_bars)[0] if len(tf_bars) >= 7 else None
                    factors[name] = {"bullish": 1, "bearish": -1, "neutral": 0}.get(direction)
                payload = {"asset": asset, "model_version": MODEL, "observation_date": observation,
                           "generated_at": now.isoformat(), "factors": factors,
                           "baseline_decision": baseline["decision"], **score_factors(asset, factors, fresh)}
                result = db.table("research_forecasts").upsert(payload, on_conflict="asset,model_version,observation_date", ignore_duplicates=True).execute()
                stored += len(result.data or [])
            pending = db.table("research_forecasts").select("*").eq("asset",asset).eq("model_version",MODEL).is_("evaluated_at","null").order("generated_at").limit(500).execute().data
            for row in pending:
                generated = datetime.fromisoformat(row["generated_at"].replace("Z","+00:00"))
                if bars[0]["datetime"][:10] > generated.date().isoformat():
                    continue
                candidate = grade_decision(bars, generated, row["decision"], as_of=now)
                baseline = grade_decision(bars, generated, row["baseline_decision"], as_of=now)
                if candidate is None or baseline is None:
                    continue
                db.table("research_forecasts").update({
                    "outcome": candidate["outcome"], "pnl_pct": candidate["pnl_pct"],
                    "baseline_pnl_pct": baseline["pnl_pct"], "entry_date": candidate["entry_date"],
                    "exit_date": candidate["exit_date"], "evaluated_at": now.isoformat()
                }).eq("id",row["id"]).is_("evaluated_at","null").execute()
                evaluated += 1
        except Exception as exc:
            errors[asset] = type(exc).__name__
    clear_cache()
    return {"stored": stored, "evaluated": evaluated, "asset_errors": errors}

@ttl_cache(seconds=60)
async def get_research(asset: str) -> dict:
    db = get_supabase()
    latest = db.table("research_forecasts").select("*").eq("asset",asset).eq("model_version",MODEL).order("generated_at",desc=True).limit(1).execute().data
    query = db.table("research_forecasts").select("pnl_pct,baseline_pnl_pct,outcome").eq("asset",asset).eq("model_version",MODEL).not_.is_("evaluated_at","null").order("id")
    rows = []
    offset = 0
    while True:
        batch = query.range(offset,offset+499).execute().data
        rows.extend(batch)
        if len(batch) < 500:
            break
        offset += 500
    n = len(rows)
    return {"asset": asset, "model_version": MODEL, "latest": latest[0] if latest else None,
            "evaluated": n, "candidate_mean_pct": round(sum(float(r["pnl_pct"]) for r in rows)/n,3) if n else None,
            "baseline_mean_pct": round(sum(float(r["baseline_pnl_pct"]) for r in rows)/n,3) if n else None,
            "status": "collecting_evidence", "methodology": "Paired five-session forward returns, uncalibrated heuristic score; overlapping forecasts are not trades."}
