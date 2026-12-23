from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.services import tickerall_service as feed, tickerall_stream as stream
from app.services.forming_candles import FormingCandles

HOUR=datetime(2026,12,23,17,tzinfo=timezone.utc)
GOLD="XAUUSD"


def candle(stamp,o,h,l,c):
    return {"timestamp":int(stamp.timestamp()),"open":o,"high":h,"low":l,"close":c}


def test_fresh_bid_ties_rollover_and_stale_stream():
    bars = FormingCandles()
    for secs,price in [(0,99),(10,103),(15,90),(18,100),(18,101),(18,101),(17,999)]:
        stamp=HOUR+timedelta(seconds=secs)
        bars.ingest(GOLD,stamp,price,stamp)
    bar=bars.snapshot(HOUR+timedelta(seconds=20))[GOLD]["H1"]
    assert [bar[k] for k in ("open","high","low","close","samples")]==[99,103,90,101,5]
    assert bar["provisional"] and bar["datetime"]==feed.iso(HOUR)
    assert not bars.snapshot(HOUR+timedelta(seconds=49))
    later=HOUR+timedelta(hours=1)
    bars.ingest(GOLD,later,105,later)
    next_bar=bars.snapshot(later)[GOLD]["H1"]
    assert next_bar["open"]==next_bar["low"]==next_bar["high"]==next_bar["close"]==105


def test_hourly_seed_uses_real_opens_and_never_replaces_live_close():
    bars=FormingCandles()
    now=HOUR+timedelta(minutes=22)
    bars.observe_hour(GOLD,"M5",[candle(HOUR,95,103,92,102),candle(HOUR+timedelta(minutes=5),102,112,99,104)],now)
    assert bars.snapshot(now)=={}
    bars.ingest(GOLD,now,109,now)
    b=bars.snapshot(now)[GOLD]["H1"]
    assert [b[k] for k in ("open","high","low","close")]==[95,112,92,109]
    bars.observe_hour(GOLD,"H1",[candle(HOUR,94,113,89,108)],now)
    bars.observe_hour(GOLD,"M1",[candle(HOUR,96,99,90,98)],now)
    bars.observe_hour("OTHER","H1",[candle(HOUR,15,16,14,15)],now)
    b=bars.snapshot(now)[GOLD]["H1"]
    assert [b[k] for k in ("open","high","low","close")]==[94,113,89,109]
    bars.clear()
    assert not bars.snapshot(now) and not bars.hourly


async def test_broker_partial_hour_is_display_only(monkeypatch):
    now=HOUR+timedelta(minutes=20)
    monkeypatch.setattr(feed,"now",lambda:now)
    monkeypatch.setattr(stream,"FORMING",FormingCandles())
    prev=HOUR-timedelta(hours=1)
    response={"symbol":GOLD,"timeframe":"H1","count":2,"coverage":"complete","truncated":False,
              "candles":[candle(prev,89,100,80,94),candle(HOUR,95,110,91,99)]}
    monkeypatch.setattr(feed,"get",AsyncMock(return_value=response))
    monkeypatch.setattr(feed,"path",lambda _: "/demo/candles")
    rows,report=await feed.request_window(GOLD,"H1",prev,now)
    assert report["count"]==len(rows)==1 and rows[0]["bar_start"]==feed.iso(prev)
    stream.FORMING.ingest(GOLD,now,107,now)
    b=stream.FORMING.snapshot(now)[GOLD]["H1"]
    assert [b[k] for k in ("open","high","low","close")]==[95,110,91,107]
    response["candles"][-1]["high"]=80
    with pytest.raises(feed.FeedError,match="InvalidOHLC"):
        await feed.request_window(GOLD,"H1",prev,now)
