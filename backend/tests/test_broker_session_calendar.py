from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import json
import pytest
from app.services import broker_session_calendar as c,tickerall_service as feed
T=datetime(2026,1,5,tzinfo=timezone.utc)
def test_reviewed_sessions_and_expiry(monkeypatch):
    settings=SimpleNamespace(tickerall_session_calendar_json="")
    monkeypatch.setattr(c,"get_settings",lambda:settings)
    assert c.windows("GOLDm",T) is None
    data={"source":"operator-reviewed broker session notice","reviewed_until":(T+timedelta(days=7)).isoformat(),"symbols":{"GOLDm":[[T.isoformat(),(T+timedelta(hours=10)).isoformat()]]}}
    settings.tickerall_session_calendar_json=json.dumps(data)
    intervals=c.windows("GOLDm",T)
    assert c.covers(intervals,T,T+timedelta(hours=1))
    assert not c.covers(intervals,T,T+timedelta(hours=11))
    with pytest.raises(feed.FeedError,match="CalendarReviewRequired"):c.windows("NAS100m",T)
    with pytest.raises(feed.FeedError,match="CalendarReviewRequired"):c.windows("GOLDm",T+timedelta(days=8))
