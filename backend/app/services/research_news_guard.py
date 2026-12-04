"""Conservative calendar overlay for outbound research alerts.
FRED release dates have no verified intraday time. A date-only high impact
event blocks new alerts for the entire UTC date; lifecycle messages continue.
"""
from datetime import datetime,timezone,timedelta
from app.services.news_service import get_upcoming_calendar

def classify(events,now):
    if not isinstance(events,list) or not events:return {"allowed":False,"state":"calendar_unavailable"}
    blocked=[]
    for event in events:
        if event.get("importance")!="high":continue
        try:
            d=datetime.fromisoformat(str(event["scheduled_at"]).replace("Z","+00:00"))
            # FRED currently supplies date-only values, often represented as midnight.
            if d.date()==now.date():blocked.append(str(event.get("release_name","High-impact event"))[:120])
        except (ValueError,TypeError,KeyError):return {"allowed":False,"state":"calendar_invalid"}
    return {"allowed":not blocked,"state":"high_impact_release_day" if blocked else "no_listed_high_impact_today","events":blocked,"methodology":"Date-only official calendar; coverage is not proof that all releases are listed."}
async def check(now=None):
    try:return classify(await get_upcoming_calendar(7),now or datetime.now(timezone.utc))
    except Exception:return {"allowed":False,"state":"calendar_unavailable"}
