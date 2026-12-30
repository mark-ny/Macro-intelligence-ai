"""Heuristic pattern and intraday session research; no execution."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo
import httpx
from app.config import get_settings
from app.database import get_supabase
from app.cache import clear_cache, ttl_cache
from app.services.market_data_service import ASSET_SYMBOLS, TIME_SERIES_URL, get_stored_bars
from app.services.ict_service import detect_swings, detect_market_structure_shifts, detect_order_blocks

NY = ZoneInfo("America/New_York")
WINDOWS = {"asia": (20,0,24,0), "london": (2,0,5,0), "new_york": (7,0,10,0), "cash_open": (9,30,11,0)}
INTERVAL = timedelta(minutes=15)

def utc_time(value):
    d = datetime.fromisoformat(value.replace("Z","+00:00"))
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)

def normalize_intraday(values, now):
    rows = {}
    for v in values:
        stamp = utc_time(v["datetime"])
        if stamp + INTERVAL > now:
            continue
        if stamp.second or stamp.microsecond or stamp.minute % 15:
            raise ValueError("unaligned bar")
        o,h,l,c = (float(v[k]) for k in ("open","high","low","close"))
        if not all(isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
            raise ValueError("invalid OHLC")
        row = {"datetime":stamp.isoformat(),"open":o,"high":h,"low":l,"close":c}
        if stamp in rows and rows[stamp]!=row:
            raise ValueError("conflicting duplicate intraday bar")
        rows[stamp] = row
    return [rows[k] for k in sorted(rows)]

async def refresh_intraday():
    db = get_supabase()
    settings = get_settings()
    now = datetime.now(timezone.utc)
    errors, written = {}, 0
    async with httpx.AsyncClient(timeout=25) as client:
        for asset,symbol in ASSET_SYMBOLS.items():
            try:
                r = await client.get(TIME_SERIES_URL,params={"symbol":symbol,"interval":"15min","timezone":"UTC","outputsize":480,"apikey":settings.twelvedata_api_key})
                r.raise_for_status()
                p = r.json()
                if p.get("status")=="error" or not isinstance(p.get("values"),list):
                    raise ValueError("provider unavailable")
                bars = normalize_intraday(p["values"],now)
                if not bars or now-utc_time(bars[-1]["datetime"])>timedelta(days=4):
                    raise ValueError("missing or stale intraday bars")
                rows = [{"asset":asset,"bar_start":b["datetime"],**{k:b[k] for k in ("open","high","low","close")}} for b in bars]
                db.table("intraday_prices").upsert(rows,on_conflict="asset,bar_start").execute()
                db.table("intraday_prices").delete().eq("asset",asset).lt("bar_start",(now-timedelta(days=45)).isoformat()).execute()
                written += len(rows)
            except Exception as exc:
                errors[asset] = type(exc).__name__
    clear_cache()
    return {"rows_written":written,"asset_errors":errors}

def session_windows(bars, now, asset=None):
    by_stamp = {utc_time(b["datetime"]):b for b in bars if utc_time(b["datetime"])+INTERVAL<=now}
    result = []
    day = now.astimezone(NY).date()
    for offset in range(4):
        d = day-timedelta(days=offset)
        for name,(sh,sm,eh,em) in WINDOWS.items():
            start = datetime(d.year,d.month,d.day,sh,sm,tzinfo=NY).astimezone(timezone.utc)
            end = (datetime(d.year,d.month,d.day,tzinfo=NY)+timedelta(hours=eh,minutes=em)).astimezone(timezone.utc)
            expected = int((end-start)/INTERVAL)
            selected = [by_stamp[start+i*INTERVAL] for i in range(expected) if start+i*INTERVAL in by_stamp]
            state = "complete" if end<=now and len(selected)==expected else "incomplete"
            entry = {"date":d.isoformat(),"name":name,"state":state,"bars":len(selected),"expected":expected}
            # Keep the strict evidence gate independent of display explanations.
            cash_open = datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(timezone.utc)
            cash_close = cash_open + timedelta(hours=6, minutes=30)
            regular = [start+i*INTERVAL for i in range(expected)
                       if d.weekday() < 5 and cash_open <= start+i*INTERVAL < cash_close]
            if state == "complete":
                coverage = "complete"
            elif now < start:
                coverage = "upcoming"
            elif asset == "NQ" and not regular and not selected:
                coverage = "outside_regular_QQQ_hours"
            elif now < end:
                coverage = "in_progress"
            elif asset == "NQ" and regular and len(selected) == len(regular) and all(t in by_stamp for t in regular):
                coverage = "partial_QQQ_hours"
            else:
                coverage = "partial" if selected else "no_bars"
            entry["coverage"] = coverage
            if state=="complete":
                entry.update({"open":selected[0]["open"],"close":selected[-1]["close"],"high":max(b["high"] for b in selected),"low":min(b["low"] for b in selected)})
            result.append(entry)
    return result

def advanced_patterns(bars):
    # FVG confirmation is the third candle, never the middle candle.
    gaps, inverse, bpr, breakers = [], [], [], []
    for i in range(2,len(bars)):
        a,c=bars[i-2],bars[i]
        gap = None
        if c["low"]>a["high"]:
            gap={"direction":"bullish","low":a["high"],"high":c["low"]}
        elif c["high"]<a["low"]:
            gap={"direction":"bearish","low":c["high"],"high":a["low"]}
        if gap:
            gap.update({"confirmed_at":c["datetime"],"index":i})
            for old in gaps[-40:]:
                if old["direction"]!=gap["direction"]:
                    low,high=max(old["low"],gap["low"]),min(old["high"],gap["high"])
                    if low<high:
                        bpr.append({"low":low,"high":high,"confirmed_at":c["datetime"]})
            gaps.append(gap)
    for g in gaps:
        for b in bars[g["index"]+1:]:
            if (g["direction"]=="bullish" and b["close"]<g["low"]) or (g["direction"]=="bearish" and b["close"]>g["high"]):
                inverse.append({"low":g["low"],"high":g["high"],"direction":"bearish" if g["direction"]=="bullish" else "bullish","confirmed_at":b["datetime"]})
                break
    # Conservative breaker candidate: confirmed swing break, then a close
    # back beyond the broken opposite swing level. Not an exact order-block fill.
    for i in range(6,len(bars)):
        prefix=bars[max(0,i-30):i]
        swings=detect_swings(prefix,window=2)
        highs=[s["price"] for s in swings if s["type"]=="swing_high"]
        lows=[s["price"] for s in swings if s["type"]=="swing_low"]
        if not highs or not lows:
            continue
        prev,b=bars[i-1],bars[i]
        if prev["close"]>highs[-1] and b["close"]<highs[-1]:
            breakers.append({"direction":"bearish","level":highs[-1],"confirmed_at":b["datetime"]})
        elif prev["close"]<lows[-1] and b["close"]>lows[-1]:
            breakers.append({"direction":"bullish","level":lows[-1],"confirmed_at":b["datetime"]})
    return {"inverse_fvg":inverse[-12:],"balanced_price_ranges":bpr[-12:],"breaker_candidates":breakers[-12:]}

def liquidity_levels(bars):
    if not bars: return []
    price=bars[-1]["close"]
    candidates=[]
    for s in detect_swings(bars,window=3):
        side="buy_side" if s["type"]=="swing_high" else "sell_side"
        level=s["price"]
        later=bars[s["index"]+1:]
        swept=any(b["high"]>=level if side=="buy_side" else b["low"]<=level for b in later)
        if not swept and (level>price if side=="buy_side" else level<price):
            candidates.append({"side":side,"level":level,"date":s["datetime"],"distance_pct":round(abs(level/price-1)*100,3)})
    return sorted(candidates,key=lambda x:x["distance_pct"])[:10]

@ttl_cache(seconds=120)
async def get_advanced(asset):
    now=datetime.now(timezone.utc)
    daily=[b for b in await get_stored_bars(asset,days_back=365) if b["datetime"][:10]<now.date().isoformat()]
    db=get_supabase()
    rows=db.table("intraday_prices").select("bar_start,open,high,low,close").eq("asset",asset).order("bar_start",desc=True).limit(900).execute().data
    bars=sorted([{"datetime":r["bar_start"],**{k:float(r[k]) for k in ("open","high","low","close")}} for r in rows],key=lambda b:utc_time(b["datetime"]))
    bars=[b for b in bars if utc_time(b["datetime"])+INTERVAL<=now]
    sessions=session_windows(bars,now,asset)
    contiguous=[]
    for bar in bars[-240:]:
        if contiguous and utc_time(bar["datetime"])-utc_time(contiguous[-1]["datetime"])!=INTERVAL:
            contiguous=[]
        contiguous.append(bar)
    po3=[]
    for asia in [s for s in sessions if s["name"]=="asia" and s["state"]=="complete"]:
        next_day=(datetime.fromisoformat(asia["date"]).date()+timedelta(days=1)).isoformat()
        london=next((s for s in sessions if s["date"]==next_day and s["name"]=="london" and s["state"]=="complete"),None)
        ny=next((s for s in sessions if s["date"]==next_day and s["name"]=="new_york" and s["state"]=="complete"),None)
        if london and ny:
            side="bullish" if london["low"]<asia["low"] and ny["close"]>asia["high"] else "bearish" if london["high"]>asia["high"] and ny["close"]<asia["low"] else "unconfirmed"
            po3.append({"date":next_day,"pattern":side})
    return {"asset":asset,"daily_as_of":daily[-1]["datetime"] if daily else None,
        "intraday_as_of":bars[-1]["datetime"] if bars else None,
        "liquidity":liquidity_levels(daily),"daily_patterns":advanced_patterns(daily),
        "intraday_patterns":advanced_patterns(contiguous),"sessions":sessions,"power_of_three":po3,
        "methodology":"Heuristic FVG inversions, opposite-gap overlap, failed swing-break candidates and unswept pivots. NY-local session windows use DST; missing coverage stays incomplete. NQ uses QQQ, not overnight futures."}
