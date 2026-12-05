"""Operator-reviewed exact provider session intervals, not inferred exchange hours.
Positive windows can guide gap repair; closures require explicit review coverage.
No calendar is independently verified merely by configuring this document.
"""
import json
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed

def reviewed(symbol,now,provider="tickerall",raw=None):
    if provider not in ("tickerall","marginpad"):raise feed.FeedError("CalendarReviewRequired")
    if raw is None:raw=getattr(get_settings(),provider+"_session_calendar_json","")
    if not raw:return None
    try:
        if len(raw)>128000:raise ValueError()
        obj=json.loads(raw)
        source=obj["source"]
        if not isinstance(source,str) or not source.strip() or len(source)>250:raise ValueError()
        if obj.get("provider",provider)!=provider:raise ValueError()
        until=feed.parse(obj["reviewed_until"])
        if until<=now or until>now+timedelta(days=400):raise ValueError()
        start=feed.parse(obj["reviewed_from"]) if obj.get("reviewed_from") else None
        if start is not None and (start>=until or until-start>timedelta(days=400)):raise ValueError()
        data=obj["symbols"].get(symbol)
        if not isinstance(data,list) or not data or len(data)>500:raise ValueError()
        parsed=[(feed.parse(x[0]),feed.parse(x[1])) for x in data if isinstance(x,list) and len(x)==2]
        if len(parsed)!=len(data) or any(a>=b or b>until or (start is not None and a<start) for a,b in parsed):raise ValueError()
        parsed.sort()
        if any(b>c for (a,b),(c,d) in zip(parsed,parsed[1:])):raise ValueError()
        return {"windows":parsed,"start":start,"until":until,"source":source}
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError,feed.FeedError):
        raise feed.FeedError("CalendarReviewRequired") from None

def windows(symbol,now,provider="tickerall"):
    result=reviewed(symbol,now,provider)
    return result["windows"] if result else None

def covers(intervals,start,end):
    return any(a<=start and end<=b for a,b in intervals)

def status(symbol,now,provider="tickerall",raw=None):
    try:review=reviewed(symbol,now,provider,raw)
    except feed.FeedError:return {"state":"review_required","mode":"invalid_or_expired","independently_verified":False}
    if not review:return {"state":"unknown","mode":"not_configured","independently_verified":False}
    windows_=review["windows"]
    opened=any(a<=now<b for a,b in windows_)
    closed=not opened and review["start"] is not None and review["start"]<=now<review["until"]
    upcoming=next((a.isoformat() for a,b in windows_ if a>now),None)
    return {"state":"reviewed_open" if opened else "reviewed_closed" if closed else "unknown","mode":"operator_reviewed","reviewed_until":review["until"].isoformat(),"next_open":upcoming,"reviewed_from":review["start"].isoformat() if review["start"] else None,"source":review["source"],"interval_count":len(windows_),"independently_verified":False}

def repair_gaps(bars,seconds,as_of,intervals):
    delta=timedelta(seconds=seconds);stamps=[feed.parse(b["datetime"]) for b in bars];out=[]
    for a,b in zip(stamps,stamps[1:]):
        diff=b-a
        if delta<diff<=delta*5 and not diff%delta and b+delta<=as_of and covers(intervals,a,b+delta):
            out.append((a+delta,b-delta))
    return out

def observed_status(schedule,quote,provider,now):
    """Evidence about this instant only, never derive a future calendar from ticks."""
    state="unknown"
    if provider=="marginpad":
        if quote.get("state")=="market_closed" and quote.get("diagnostic")=="MarketClosed" and quote.get("checked_at"):
            try:
                if timedelta(0)<=now-feed.parse(quote["checked_at"])<=timedelta(seconds=180):state="provider_reported_closed"
            except (TypeError,ValueError,feed.FeedError):pass
        elif quote.get("state")=="recent" and quote.get("as_of"):
            try:
                if timedelta(0)<=now-feed.parse(quote["as_of"])<=timedelta(seconds=30):state="recent_provider_price"
            except (TypeError,ValueError,feed.FeedError):pass
    elif provider=="tickerall":
        if quote.get("fresh") and quote.get("timestamp"):
            try:
                if timedelta(0)<=now-feed.parse(quote["timestamp"])<=timedelta(seconds=30):state="recent_broker_tick"
            except (TypeError,ValueError,feed.FeedError):pass
    conflict=(schedule.get("state")=="reviewed_open" and state=="provider_reported_closed") or (schedule.get("state")=="reviewed_closed" and state in ("recent_provider_price","recent_broker_tick"))
    return {"schedule":schedule,"observed_state":state,"checked_at":now.isoformat(),"conflict":conflict,"future_schedule_verified":False}
