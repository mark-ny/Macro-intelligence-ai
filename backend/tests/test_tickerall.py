from datetime import datetime,timezone,timedelta
import pytest
from app.services.tickerall_service import normalize,FeedError
T=datetime(2026,1,5,tzinfo=timezone.utc)
def payload():
    return {"symbol":"GOLDm","timeframe":"M15","count":2,"coverage":"complete","truncated":False,"candles":[{"timestamp":int((T+i*timedelta(minutes=15)).timestamp()),"open":100,"high":102,"low":98,"close":101} for i in range(2)]}
def test_only_completed_utc_candles():
    p=payload()
    rows=normalize(p,"GOLDm","M15",T,T+timedelta(minutes=20),T+timedelta(minutes=20))
    assert len(rows)==1 and rows[0]["bar_start"]==T.isoformat() and rows[0]["tick_volume"] is None
def test_identity_and_time_basis():
    with pytest.raises(FeedError,match="ResponseIdentityMismatch"):
        normalize(payload(),"QQQ","M15",T,T,T)
    with pytest.raises(FeedError,match="UnknownTimeBasis"):
        normalize({**payload(),"timeBasis":"broker"},"GOLDm","M15",T,T,T)
def test_bad_ohlc():
    p=payload();p["candles"][0]["high"]=99
    with pytest.raises(FeedError,match="InvalidOHLC"):
        normalize(p,"GOLDm","M15",T,T+timedelta(hours=1),T+timedelta(hours=1))

def test_schedule_prioritizes_native_learning_frames():
    from app.services.tickerall_service import scheduled_plan
    counts={"M15":1200,"H1":300,"H4":0}
    assert scheduled_plan(1,counts,{})==("backfill","H4")
    assert scheduled_plan(0,counts,{})==("recent","M15")
    assert scheduled_plan(2,counts,{})==("recent","H1")
    assert scheduled_plan(4,counts,{})==("recent","H4")
    assert scheduled_plan(6,counts,{})==("repair","M15")
    assert scheduled_plan(1,counts,{"H4":"floor","H1":"complete"})==("backfill","M15")

def test_short_gap_candidates_skip_weekends_long_and_unclosed():
    from app.services.tickerall_service import gap_candidates
    t=T+timedelta(hours=10)
    stamps=[t,t+timedelta(minutes=45),t+timedelta(hours=3),t+timedelta(hours=3,minutes=30)]
    bars=[{"datetime":x.isoformat()} for x in stamps]
    assert gap_candidates(bars,"M15",t+timedelta(hours=3,minutes=35))==[(t+timedelta(minutes=15),t+timedelta(minutes=30))]
    weekend=[{"datetime":(x+timedelta(days=5)).isoformat()} for x in stamps]
    assert gap_candidates(weekend,"M15",t+timedelta(days=6))==[]

def test_gap_repair_requires_exact_completed_native_intervals(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock,Mock
    from app.services import tickerall_service as f
    t=T+timedelta(hours=10)
    monkeypatch.setattr(f,"now",lambda:t+timedelta(hours=2))
    monkeypatch.setattr(f,"verify_symbol",AsyncMock())
    monkeypatch.setattr(f,"repair_history",lambda *_:[{"datetime":t.isoformat()},{"datetime":(t+timedelta(minutes=45)).isoformat()}])
    store=Mock()
    monkeypatch.setattr(f,"store",store)
    response={"coverage":"complete","truncated":False,"count":1}
    request=AsyncMock(return_value=([{"bar_start":(t+timedelta(minutes=15)).isoformat()}],response))
    monkeypatch.setattr(f,"request_window",request)
    result=asyncio.run(f.repair_recent_gap("GOLDm","M15",0))
    assert result["state"]=="unresolved" and result["recovered_intervals"]==1 and result["expected_intervals"]==2
    request.assert_awaited_once_with("GOLDm","M15",t,t+timedelta(minutes=45))
    request.return_value=([{"bar_start":(t+timedelta(minutes=15)).isoformat()},{"bar_start":(t+timedelta(minutes=30)).isoformat()}],response)
    assert asyncio.run(f.repair_recent_gap("GOLDm","M15",0))["state"]=="recovered"
    store.reset_mock()
    request.return_value=([{"bar_start":(t+timedelta(minutes=16)).isoformat()}],response)
    with pytest.raises(FeedError,match="MisalignedRepairCandle"):
        asyncio.run(f.repair_recent_gap("GOLDm","M15",0))
    store.assert_not_called()

def test_gap_repair_route_requires_admin():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/api/broker-data/admin/repair-gap?symbol=GOLDm").status_code==401


def test_extended_repair_windows_and_all_frame_rotation():
    from app.services import tickerall_service as f
    t=T+timedelta(hours=10)
    def bars(a,b):return [{"datetime":x.isoformat()} for x in (a,b)]
    assert f.repair_windows(bars(t,t+timedelta(minutes=110)),"M5",t+timedelta(hours=3))==[(t+timedelta(minutes=5),t+timedelta(minutes=105))]
    assert f.repair_windows(bars(t,t+timedelta(days=1)),"M1",t+timedelta(days=2))
    assert f.repair_windows(bars(T+timedelta(days=4,hours=21),T+timedelta(days=6,hours=23)),"H1",T+timedelta(days=8))==[]
    assert f.repair_windows(bars(T,T+timedelta(days=2)),"D1",T+timedelta(days=5))
    assert f.repair_windows(bars(T,T+timedelta(days=14)),"W1",T+timedelta(days=30))
    assert f.repair_windows(bars(T,T.replace(month=3)),"MN1",T.replace(month=5))
    for operation in ("recent","repair"):
        assert {frame for slot in range(18) for op,frame in [f.maintenance_plan(slot)] if op==operation}==set(f.FRAMES)

def test_live_sync_catches_up_after_outage(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.services import terminal_live_service as live,tickerall_service as f
    monkeypatch.setattr(live,"get_settings",lambda:SimpleNamespace(tickerall_gold_symbol="GOLDm",tickerall_history_enabled=True))
    monkeypatch.setattr(f,"configured",lambda:True)
    monkeypatch.setattr(f,"now",lambda:T+timedelta(hours=6))
    monkeypatch.setattr(f,"history",lambda *_:{"bars":[{"datetime":T.isoformat()}]})
    recent=AsyncMock(return_value={"state":"updated","count":200})
    monkeypatch.setattr(f,"recent",recent)
    assert asyncio.run(live.gold_sync("M1"))["count"]==200
    recent.assert_awaited_once_with("GOLDm","M1")
