"""Shared market data store.

This is the one place that talks to Twelve Data for OHLC bars — ICT
analysis, Historical Learning, and every Top-Down Analysis calculation
(seasonality, correlation, IPDA ranges) all read the same persisted
market_prices table instead of each hitting the API separately. That
used to be two separate live-fetch paths (ICT and History); consolidating
them here directly serves the project's "minimize duplicate API
requests" goal now that two more features need the same bars.
"""
from datetime import datetime, timedelta, timezone

import math
import asyncio
from datetime import date

import httpx

from app.cache import clear_cache, ttl_cache
from app.config import get_settings
from app.database import get_supabase

TIME_SERIES_URL = "https://api.twelvedata.com/time_series"

ASSET_SYMBOLS: dict[str, str] = {
    "XAUUSD": "XAU/USD",
    "NQ": "QQQ",  # proxy — real NQ futures data is a paid feed everywhere we checked
}


class MarketFeedError(ValueError):
    """Safe machine-readable diagnostic, never includes provider payload or URL."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def completed_daily_values(values, as_of=None):
    """Validate completed dates only; today's open session is not history.

    Identical duplicate rows can be collapsed. Conflicting duplicates,
    invalid completed prices and future dates fail closed.
    """
    now = as_of or datetime.now(timezone.utc)
    if not isinstance(values, list):
        raise MarketFeedError("InvalidProviderPayload")
    by_date = {}
    for value in values:
        try:
            day = date.fromisoformat(str(value["datetime"])[:10])
        except (TypeError, ValueError, KeyError):
            raise MarketFeedError("InvalidCandleDate") from None
        if day > now.date():
            raise MarketFeedError("FutureDailyCandle")
        if day == now.date():
            continue
        try:
            row = {"datetime": day.isoformat(), **{k: float(value[k]) for k in ("open", "high", "low", "close")}}
        except (TypeError, ValueError, KeyError, OverflowError):
            raise MarketFeedError("InvalidCompletedOHLC") from None
        o, h, l, c = (row[k] for k in ("open", "high", "low", "close"))
        if not all(math.isfinite(v) and v > 0 for v in (o,h,l,c)):
            raise MarketFeedError("InvalidCompletedOHLC")
        if not l <= min(o,c) <= max(o,c) <= h:
            raise MarketFeedError("InconsistentCompletedOHLC")
        if day in by_date and by_date[day] != row:
            raise MarketFeedError("ConflictingDailyDuplicates")
        by_date[day] = row
    if not by_date:
        raise MarketFeedError("NoCompletedDailyCandles")
    if (now.date() - max(by_date)).days > 7:
        raise MarketFeedError("StaleCompletedDailyFeed")
    return [by_date[d] for d in sorted(by_date)]


def daily_request_params(symbol, outputsize, api_key, now):
    # Twelve Data daily dates follow market-local time. Its end_date
    # boundary is exclusive. Bound the request before today's UTC date;
    # the response validator independently rejects future dates.
    return {"symbol":symbol,"interval":"1day","outputsize":outputsize,
            "end_date":now.date().isoformat(),"apikey":api_key}


async def fetch_daily_bars(asset: str, outputsize: int = 150) -> list[dict]:
    settings = get_settings()
    if not settings.twelvedata_api_key:
        raise RuntimeError("TWELVEDATA_API_KEY is not set — see README > Local development.")
    if asset not in ASSET_SYMBOLS:
        raise ValueError(f"Unknown asset '{asset}'. Valid: {sorted(ASSET_SYMBOLS)}")

    now = datetime.now(timezone.utc)
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(
            TIME_SERIES_URL,
            params=daily_request_params(ASSET_SYMBOLS[asset],outputsize,settings.twelvedata_api_key,now),
        )
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload,dict):
        raise MarketFeedError("InvalidProviderPayload")
    if payload.get("status") == "error":
        code = payload.get("code")
        raise MarketFeedError("ProviderRateLimited" if code in (429,"429") else "ProviderRejectedRequest")

    return completed_daily_values(payload.get("values"),now)


def validate_daily_bars(bars: list[dict], as_of: datetime | None = None) -> None:
    """Reject invalid candles and stale daily feeds before persisting them.
    Seven calendar days is a conservative tolerance for weekends/holidays,
    not a guarantee that every trading session is present."""
    now = as_of or datetime.now(timezone.utc)
    today = now.date()
    if not bars:
        raise ValueError("empty market feed")
    dates = set()
    for bar in bars:
        day = datetime.fromisoformat(bar["datetime"][:10]).date()
        if day > today or day in dates:
            raise ValueError("future or duplicate candle")
        dates.add(day)
        o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
        if not all(math.isfinite(v) and v > 0 for v in (o, h, l, c)):
            raise ValueError("invalid OHLC value")
        if not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError("inconsistent OHLC range")
    if (today - max(dates)).days > 7:
        raise ValueError("stale daily market feed")


def refresh_window(completed_count, last_date, now, requested=1500):
    """Bootstrap history once; refresh recent overlaps for established feeds."""
    if last_date and completed_count >= requested:
        age = (now.date()-date.fromisoformat(last_date)).days
        if 0 < age <= 45:
            return min(requested,60)
    return requested


def require_overlap(bars, last_date, incremental):
    if incremental and last_date not in {b["datetime"][:10] for b in bars}:
        raise MarketFeedError("MissingRecentHistoryOverlap")


def safe_feed_error(exc):
    if isinstance(exc, MarketFeedError):
        return exc.code
    if isinstance(exc,httpx.HTTPStatusError):
        return "HTTPStatus"+str(exc.response.status_code)
    return type(exc).__name__


async def refresh_market_prices(outputsize: int = 1500) -> dict:
    """Strict completed-bar ingestion with bounded retry and incremental history.

    Keep existing validated history; no substitute prices and no false success.
    """
    supabase = get_supabase()
    rows_total = 0
    errors = {}
    windows = {}
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()

    for asset in ASSET_SYMBOLS:
        try:
            existing = (supabase.table("market_prices").select("date",count="exact")
                .eq("asset",asset).lt("date",today).order("date",desc=True).limit(1).execute())
            last_date = existing.data[0]["date"] if existing.data else None
            window = refresh_window(existing.count or 0,last_date,now,outputsize)
            windows[asset] = window
            for attempt in range(2):
                try:
                    bars = await fetch_daily_bars(asset, outputsize=window)
                    validate_daily_bars(bars,now)
                    require_overlap(bars,last_date,window<outputsize)
                    break
                except (MarketFeedError, httpx.TransportError, httpx.HTTPStatusError) as exc:
                    # No repeated calls for rejected credentials, entitlement or quota.
                    if isinstance(exc,MarketFeedError) and exc.code in ("ProviderRateLimited","ProviderRejectedRequest"):
                        raise
                    if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code<500:
                        raise
                    if attempt:
                        raise
                    await asyncio.sleep(1)
            rows = [
                {"asset":asset,"date":b["datetime"][:10],"open":b["open"],"high":b["high"],"low":b["low"],"close":b["close"]}
                for b in bars
            ]
            for i in range(0,len(rows),500):
                supabase.table("market_prices").upsert(rows[i:i+500],on_conflict="asset,date").execute()
            rows_total += len(rows)
        except Exception as exc:
            errors[asset] = safe_feed_error(exc)

    if rows_total:
        clear_cache()
    return {"rows_upserted":rows_total,"assets_with_errors":errors,"requested_windows":windows}


@ttl_cache(seconds=1800)
async def get_stored_bars(asset: str, days_back: int | None = None) -> list[dict]:
    """Ascending-by-date bars from Supabase, shaped like fetch_daily_bars()
    so every existing consumer of that shape keeps working unchanged."""
    supabase = get_supabase()
    query = supabase.table("market_prices").select("date, open, high, low, close").eq("asset", asset).lt("date",datetime.now(timezone.utc).date().isoformat())
    if days_back is not None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")
        query = query.gte("date", cutoff)
    rows = []
    offset = 0
    while True:
        result = query.order("date").range(offset, offset + 499).execute()
        rows.extend(result.data)
        if len(result.data) < 500:
            break
        offset += 500
    return [
        {"datetime": r["date"], "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"]}
        for r in rows
    ]


def resample_bars(bars: list[dict], period: str) -> list[dict]:
    """Aggregates ascending daily bars into weekly ('1W'), monthly ('1M'),
    or quarterly ('1Q') OHLC — used by the Intermediate perspective's
    top-down bias, the Short-Term perspective's previous-week/month
    reference levels, and Open Float's Quarterly Shift analysis, so all
    three stay consistent with each other by construction."""
    from collections import defaultdict as _defaultdict

    if period == "1D":
        return bars

    def key_fn(d: datetime):
        if period == "1W":
            return d.isocalendar()[:2]
        if period == "1Q":
            return (d.year, (d.month - 1) // 3)  # calendar quarter, not a candle count
        return (d.year, d.month)

    groups: dict[tuple, list[dict]] = _defaultdict(list)
    for bar in bars:
        date = datetime.fromisoformat(bar["datetime"][:10])
        groups[key_fn(date)].append(bar)

    resampled = []
    for key in sorted(groups):
        group = groups[key]
        resampled.append({
            "datetime": group[-1]["datetime"],
            "open": group[0]["open"],
            "high": max(b["high"] for b in group),
            "low": min(b["low"] for b in group),
            "close": group[-1]["close"],
        })
    return resampled
