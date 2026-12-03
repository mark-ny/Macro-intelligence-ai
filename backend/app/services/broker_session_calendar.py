"""Operator-reviewed broker session intervals, not inferred exchange schedules.
Optional exact UTC windows with explicit expiry; no web requests or credentials.
"""
import json
from datetime import timedelta
from app.config import get_settings
from app.services import tickerall_service as feed

def windows(symbol,now):
    raw=get_settings().tickerall_session_calendar_json
    if not raw:return None
    try:
        if len(raw)>128000:raise ValueError()
        obj=json.loads(raw)
        source=obj["source"]
        if not isinstance(source,str) or not source.strip() or len(source)>250:raise ValueError()
        until=feed.parse(obj["reviewed_until"])
        if until<=now or until>now+timedelta(days=400):raise ValueError()
        data=obj["symbols"].get(symbol)
        if not isinstance(data,list) or not data or len(data)>500:raise ValueError()
        parsed=[(feed.parse(x[0]),feed.parse(x[1])) for x in data if isinstance(x,list) and len(x)==2]
        if len(parsed)!=len(data) or any(a>=b or b>until for a,b in parsed):raise ValueError()
        parsed.sort()
        if any(b>c for (a,b),(c,d) in zip(parsed,parsed[1:])):raise ValueError()
        return parsed
    except (KeyError,ValueError,TypeError,AttributeError,feed.FeedError):
        raise feed.FeedError("CalendarReviewRequired") from None

def covers(intervals,start,end):
    return any(a<=start and end<=b for a,b in intervals)
