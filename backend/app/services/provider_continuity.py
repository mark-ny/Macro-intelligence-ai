"""Same-source display continuity. Never route execution or mix datasets."""
from datetime import timedelta
from math import isfinite
from app.services import tickerall_service as native

def historical_reference(bars,seconds,now):
    if not bars or seconds<=0:return None
    row=bars[-1]
    try:
        start=native.parse(row["datetime"]);close=float(row["close"]);end=start+timedelta(seconds=seconds)
        if end>now or not isfinite(close) or close<=0:return None
        return {"bar_start":start.isoformat(),"completed_at":end.isoformat(),"close":close,"age_seconds":max(0,int((now-end).total_seconds())),"live":False,"executable":False}
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError,native.FeedError):return None

def report(provider,symbol,reference):
    return {"provider":provider,"symbol":symbol,"state":"historical_reference_available" if reference else "no_reference",
            "last_completed_reference":reference,"live_failover":"blocked_no_verified_equivalent_feed",
            "can_substitute_for_live_quote":False,"can_mix_training_datasets":False}

def gold(symbol):
    if not native.configured() or symbol not in native.symbols():return report("tickerall",symbol,None)
    from app.database import get_supabase
    rows=native.filt(get_supabase().table("broker_candles").select("bar_start,close"),symbol,"M15").order("bar_start",desc=True).limit(1).execute().data
    bars=[{"datetime":r["bar_start"],"close":r["close"]} for r in rows]
    return report("tickerall",symbol,historical_reference(bars,900,native.now()))

def rest_reference(symbol,payload,received):
    """TickerAll MT5 quote has NO provider tick timestamp. Receive time is not tick time."""
    if not isinstance(payload,dict) or payload.get("symbol")!=symbol:raise native.FeedError("QuoteIdentityMismatch")
    result={"symbol":symbol,"received_at":received.isoformat(),"tick_at":None,"fresh":False,"executable":False,"transport":"tickerall_rest","display_only":True}
    if payload.get("bid") is None and payload.get("ask") is None:
        return {**result,"state":"not_quoted","bid":None,"ask":None}
    try:
        bid=native.finite(payload["bid"]);ask=native.finite(payload["ask"])
        if bid<=0 or ask<bid:raise ValueError()
    except (KeyError,TypeError,ValueError,OverflowError,native.FeedError):raise native.FeedError("InvalidRESTQuote") from None
    return {**result,"state":"untimestamped_reference","bid":bid,"ask":ask,"spread":ask-bid}

async def gold_rest(symbol):
    from urllib.parse import quote
    if not native.configured() or symbol not in native.symbols():raise native.FeedError("SymbolNotConfigured")
    # No session mutation from this backup path. Do not trigger extra reconnects.
    if not (await native.account(require_hot=False))["hot"]:raise native.FeedError("BrokerSessionCold")
    p=await native.get(native.path("symbols/"+quote(symbol,safe="")+"/quote"))
    return rest_reference(symbol,p,native.now())


def quality_report(provider,symbol,bars,seconds,as_of):
    """Bounded audit of native completed bars; never assume weekends/holidays."""
    from app.services import broker_session_calendar as calendar
    stamps=[];invalid=0;duplicates=0;seen=set()
    for bar in bars[-600:]:
        try:
            stamp=native.parse(bar["datetime"])
            if stamp+timedelta(seconds=seconds)>as_of:raise ValueError()
            o,h,l,c=(native.finite(bar[k]) for k in ("open","high","low","close"))
            if l<=0 or not l<=min(o,c)<=max(o,c)<=h:raise ValueError()
            if stamp in seen:duplicates+=1;continue
            seen.add(stamp);stamps.append(stamp)
        except (KeyError,TypeError,ValueError,OverflowError,AttributeError,native.FeedError):invalid+=1
    stamps.sort()
    delta=timedelta(seconds=seconds)
    schedule=calendar.status(symbol,as_of,provider)
    try:intervals=calendar.windows(symbol,as_of,provider)
    except native.FeedError:intervals=None
    gaps=[(a+delta,b-delta) for a,b in zip(stamps,stamps[1:]) if b-a>delta and (b-a)%delta==timedelta(0)]
    # Only exact reviewed windows permit asserting missing session data.
    confirmed=[(a,b) for a,b in gaps if intervals and calendar.covers(intervals,a,b+delta)]
    return {"provider":provider,"symbol":symbol,"valid_completed_bars":len(stamps),
            "invalid_bars":invalid,"duplicate_timestamps":duplicates,
            "latest_completed_at":(stamps[-1]+delta).isoformat() if stamps else None,
            "age_seconds":max(0,int((as_of-stamps[-1]-delta).total_seconds())) if stamps else None,
            "observed_gaps":len(gaps),"confirmed_session_gaps":len(confirmed),
            "unclassified_gaps":len(gaps)-len(confirmed),"calendar_state":schedule["state"],
            "independent_feed_verified":False,"can_mix_training_datasets":False}


def daily_spot_reference(rows,as_of):
    """Independent Twelve Data daily spot reference, not equivalent broker bars."""
    from datetime import date
    valid=[]
    for row in rows[:30]:
        try:
            day=date.fromisoformat(row["date"]);close=native.finite(row["close"])
            if day>=as_of.date() or close<=0:continue
            valid.append((day,close))
        except (KeyError,ValueError,TypeError,OverflowError,native.FeedError):continue
    if not valid:return {"state":"unavailable","provider":"twelvedata","instrument":"XAU/USD","display_only":True,"live":False,"executable":False,"can_mix_training_datasets":False}
    day,close=max(valid)
    age=(as_of.date()-day).days
    return {"state":"stale_reference" if age>7 else "daily_reference","provider":"twelvedata","instrument":"XAU/USD","date":day.isoformat(),"close":close,
            "age_calendar_days":age,"session_alignment_verified":False,"display_only":True,"live":False,"executable":False,"can_mix_training_datasets":False}

def stored_spot_reference(as_of):
    from app.database import get_supabase
    rows=get_supabase().table("market_prices").select("date,close").eq("asset","XAUUSD").lt("date",as_of.date().isoformat()).order("date",desc=True).limit(30).execute().data
    return daily_spot_reference(rows,as_of)


def daily_discrepancy(broker_bars,spot,as_of):
    """Date-matched display diagnostic, NOT synchronized quotes or failover."""
    if spot.get("state") not in ("daily_reference","stale_reference"):return {"state":"no_independent_reference","equivalent_feed_verified":False}
    rows=[]
    for bar in broker_bars[-30:]:
        try:
            stamp=native.parse(bar["datetime"]);close=native.finite(bar["close"])
            # Coarse daily broker completion buffer; never compare a forming day.
            if stamp.date().isoformat()==spot["date"] and stamp+timedelta(days=3)<=as_of and close>0:rows.append(close)
        except (KeyError,TypeError,ValueError,AttributeError,native.FeedError):continue
    if len(rows)!=1:return {"state":"no_unambiguous_completed_date_match","equivalent_feed_verified":False}
    reference=native.finite(spot["close"])
    if reference<=0:return {"state":"invalid_reference","equivalent_feed_verified":False}
    gap=100*(rows[0]/reference-1)
    return {"state":"review_difference" if abs(gap)>=.5 else "date_matched_reference","date":spot["date"],"broker_close":rows[0],"spot_close":reference,"difference_pct":gap,"review_threshold_pct":.5,"session_alignment_verified":False,"equivalent_feed_verified":False,"display_only":True,"can_mix_training_datasets":False}
