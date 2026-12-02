"""Read-only freshness observations; no provider calls or secrets."""
from datetime import datetime, timezone
from app.cache import ttl_cache
from app.database import get_supabase

SOURCES = (
    ("treasury", "treasury_yields", "date", "series", "10Y", 7),
    ("rates", "interest_rates", "date", "series", "FEDFUNDS", 65),
    ("dollar", "dxy_data", "date", None, None, 7),
    ("news", "economic_news", "published_at", None, None, 3),
    ("gold", "market_prices", "date", "asset", "XAUUSD", 7),
    ("nasdaq_proxy", "market_prices", "date", "asset", "NQ", 7),
    ("gold_decision", "ai_decisions", "created_at", "asset", "XAUUSD", 2),
    ("nasdaq_decision", "ai_decisions", "created_at", "asset", "NQ", 2),
)

def classify_freshness(value: str | None, max_age_days: int, now: datetime) -> dict:
    if not value:
        return {"state": "missing", "as_of": None, "age_days": None}
    day = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    age = (now.date() - day).days
    return {"state": "invalid" if age < 0 else "stale" if age > max_age_days else "recent",
            "as_of": value, "age_days": age}

@ttl_cache(seconds=60)
async def get_data_status() -> dict:
    supabase = get_supabase()
    now = datetime.now(timezone.utc)
    sources = []
    for name, table, field, filter_field, filter_value, max_age in SOURCES:
        try:
            query = supabase.table(table).select(field)
            if filter_field:
                query = query.eq(filter_field, filter_value)
            if table == "market_prices":
                query = query.lt(field,now.date().isoformat())
            rows = query.order(field, desc=True).limit(1).execute().data
            status = classify_freshness(rows[0][field] if rows else None, max_age, now)
        except Exception:
            status = {"state": "unavailable", "as_of": None, "age_days": None}
        sources.append({"source": name, "max_age_days": max_age, **status})
    return {"checked_at": now.isoformat(), "sources": sources, "all_recent": all(s["state"] == "recent" for s in sources)}
