"""Additional official macro observations; not calibrated trading signals."""
import asyncio
import httpx
from datetime import datetime, timezone
from math import isfinite
from app.cache import clear_cache, ttl_cache
from app.database import get_supabase
from app.services.treasury_service import _fetch_fred_series
from app.services.boe_service import BOE_SERIES, BOE_SOURCE_URL, fetch_bank_rate
from app.services.data_status_service import classify_freshness

SERIES = {
    "DFII10": ("10Y real Treasury yield", "%", 7, 20),
    "VIXCLS": ("VIX closing index", "index", 7, 20),
    "BAMLH0A0HYM2": ("US high-yield credit spread", "percentage points", 7, 20),
    "PCEPILFE": ("Core PCE price index", "index", 65, 1),
    "UNRATE": ("Unemployment rate", "%", 65, 1),
    "PAYEMS": ("Nonfarm payroll employment", "thousand persons", 65, 1),
    "ICSA": ("Initial jobless claims", "claims", 21, 4),
    "WALCL": ("Federal Reserve total assets", "USD millions", 21, 4),
    "DFEDTARU": ("Fed target upper bound", "%", 7, 20),
    "DFEDTARL": ("Fed target lower bound", "%", 7, 20),
    "ECBDFR": ("ECB deposit facility rate", "%", 7, 20),
    BOE_SERIES: ("Bank of England official Bank Rate", "%", 7, 20),
    "WDTGAL": ("Treasury General Account Wednesday", "USD millions", 21, 4),
    "RRPONTSYD": ("Overnight reverse repos", "USD billions", 7, 20),
    "GDPC1": ("Real GDP", "billions chained USD, SAAR", 150, 1),
}

def summarize(series: str, rows: list[dict], now: datetime) -> dict:
    name, unit, age_limit, periods = SERIES[series]
    by_date = {r["date"]: float(r["value"]) for r in rows if isfinite(float(r["value"]))}
    dates = sorted(d for d in by_date if d <= now.date().isoformat())
    latest = dates[-1] if dates else None
    prior = dates[-periods-1] if len(dates) > periods else None
    result = {"series": series, "name": name, "unit": unit, "value": by_date[latest] if latest else None,
              "change": round(by_date[latest] - by_date[prior], 4) if prior else None,
              "change_from": prior, "source_url": BOE_SOURCE_URL if series == BOE_SERIES else f"https://fred.stlouisfed.org/series/{series}",
              **classify_freshness(latest, age_limit, now)}
    # Exact matching calendar month, not a row offset when observations are missing.
    if series == "PCEPILFE" and latest:
        year = int(latest[:4]) - 1
        prior_year = f"{year:04d}" + latest[4:]
        base = by_date.get(prior_year)
        result["yoy_pct"] = round((by_date[latest] / base - 1) * 100, 3) if base and base > 0 else None
    return result

async def store_observations(db, rows):
    # These batches are deterministic upserts on (series,date), not event
    # inserts or counters. Replaying the identical batch cannot duplicate rows.
    for attempt in range(2):
        try:
            await asyncio.to_thread(lambda: db.table("macro_observations").upsert(rows, on_conflict="series,date").execute())
            return
        except httpx.TransportError:
            if attempt:
                raise
            await asyncio.sleep(1)


async def refresh_indicators(series_id: str | None = None) -> dict:
    if series_id is not None and series_id not in SERIES:
        raise ValueError("Unknown macro series")
    db = get_supabase()
    errors = {}
    total = 0
    for series in ([series_id] if series_id else SERIES):
        try:
            observations = await (fetch_bank_rate() if series == BOE_SERIES else _fetch_fred_series(series, days_back=800))
            if not observations:
                raise ValueError("empty observations")
            rows = [{"series": series, "date": r["date"], "value": r["value"]} for r in observations if isfinite(r["value"])]
            if not rows:
                raise ValueError("no valid observations")
            for i in range(0, len(rows), 500):
                await store_observations(db, rows[i:i+500])
            total += len(rows)
        except Exception as exc:
            errors[series] = type(exc).__name__
    if total:
        clear_cache()
    return {"rows_upserted": total, "series_errors": errors}

@ttl_cache(seconds=300)
async def get_indicators() -> dict:
    db = get_supabase()
    now = datetime.now(timezone.utc)
    result = []
    for series in SERIES:
        rows = db.table("macro_observations").select("date,value").eq("series",series).order("date",desc=True).limit(40).execute().data
        result.append(summarize(series, rows, now))
    return {"checked_at": now.isoformat(), "indicators": result, "methodology": "Observed changes, not forecast probabilities. Daily, weekly, monthly and quarterly series have distinct freshness thresholds; revised official observations are not point-in-time backtest data."}
