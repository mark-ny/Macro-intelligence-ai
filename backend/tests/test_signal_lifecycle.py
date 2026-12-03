from datetime import datetime,timezone,timedelta
from app.services.signal_lifecycle_service import initial_state,advance
NOW=datetime(2026,12,2,15,0,tzinfo=timezone.utc)
SIGNAL={"direction":"long","entry":100,"entry_limit":101,"stop":95,"targets":[{"price":110},{"price":115}],"expires_at":"2026-12-02T15:45:00Z"}
def bar(i,o,h,l,c):
    return {"bar_start":(NOW+timedelta(minutes=15*i)).isoformat(),"open":o,"high":h,"low":l,"close":c}
def test_entry_targets_break_even_and_stop():
    st=initial_state(SIGNAL,NOW.isoformat())
    status,st=advance(st,[bar(0,102,103,100,102)],NOW+timedelta(minutes=15))
    assert status=="tracking" and st["events"][0]["code"]=="entry_zone_touched"
    status,st=advance(st,[bar(1,104,111,103,110)],NOW+timedelta(minutes=30))
    assert status=="tracking" and st["targets_hit"]==1
    assert st["events"][-1]["code"]=="break_even_review"
    status,st=advance(st,[bar(2,110,116,109,115)],NOW+timedelta(minutes=45))
    assert status=="completed" and st["targets_hit"]==2
def test_ambiguous_entry_and_gap_fail_closed():
    st=initial_state(SIGNAL,NOW.isoformat())
    status,out=advance(st,[bar(0,100,111,94,105)],NOW+timedelta(minutes=15))
    assert status=="invalidated" and not out["entry_seen"]
    assert out["events"][-1]["code"]=="entry_exit_order_unknown"
    assert advance(st,[bar(1,100,103,99,101)],NOW+timedelta(minutes=30))[0]=="coverage_unknown"
def test_only_completed_after_delivery_and_expiry():
    st=initial_state(SIGNAL,(NOW+timedelta(minutes=1)).isoformat())
    status,out=advance(st,[bar(0,100,101,99,100),bar(1,102,103,102,103),bar(2,103,104,103,104)],NOW+timedelta(minutes=45))
    assert status=="expired" and not out["entry_seen"]
def test_replay_processed_candle_does_not_duplicate():
    st=initial_state(SIGNAL,NOW.isoformat())
    b=bar(0,100,103,99,102);status,out=advance(st,[b],NOW+timedelta(minutes=15))
    assert advance(out,[b],NOW+timedelta(minutes=15))==(status,out)

def test_lifecycle_read_retries_transport_only(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import Mock, AsyncMock
    import httpx
    import pytest
    from app.services import signal_lifecycle_service as svc
    sleep=AsyncMock()
    monkeypatch.setattr(svc.asyncio,"sleep",sleep)
    first=Mock()
    first.execute.side_effect=httpx.RemoteProtocolError("Server disconnected")
    second=Mock()
    second.execute.return_value=SimpleNamespace(data=[{"alert_key":"test"}])
    factory=Mock(side_effect=[first,second])
    assert asyncio.run(svc.read_rows(factory))==[{"alert_key":"test"}]
    assert factory.call_count==2
    sleep.assert_awaited_once_with(1)
    broken=Mock()
    broken.execute.side_effect=httpx.RemoteProtocolError("Server disconnected")
    factory=Mock(return_value=broken)
    with pytest.raises(httpx.RemoteProtocolError):
        asyncio.run(svc.read_rows(factory))
    assert factory.call_count==2
    rejected=Mock()
    rejected.execute.side_effect=ValueError("invalid query")
    factory=Mock(return_value=rejected)
    with pytest.raises(ValueError):
        asyncio.run(svc.read_rows(factory))
    assert factory.call_count==1

def test_lifecycle_refresh_reports_persistent_read_failure_without_sends(monkeypatch):
    import asyncio
    from unittest.mock import Mock, AsyncMock
    import httpx
    from app.services import signal_lifecycle_service as svc
    monkeypatch.setattr(svc,"configuration",lambda:(True,"test","123"))
    monkeypatch.setattr(svc,"valid_config",lambda *_:True)
    monkeypatch.setattr(svc.asyncio,"sleep",AsyncMock())
    db=Mock()
    query=db.table.return_value
    for name in ("select","eq","like","gte","limit","order"):
        getattr(query,name).return_value=query
    query.execute.side_effect=httpx.RemoteProtocolError("Server disconnected")
    monkeypatch.setattr(svc,"get_supabase",lambda:db)
    deliver=AsyncMock()
    monkeypatch.setattr(svc,"deliver",deliver)
    result=asyncio.run(svc.refresh_lifecycles())
    assert result=={"state":"degraded","updated":0,"sent":0,"asset_errors":{"telegram_lifecycle":"RemoteProtocolError"}}
    assert query.execute.call_count==2
    deliver.assert_not_awaited()
    query.update.assert_not_called()

def test_lifecycle_refresh_recovers_initial_database_read(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import Mock, AsyncMock
    import httpx
    from app.services import signal_lifecycle_service as svc
    monkeypatch.setattr(svc,"configuration",lambda:(True,"test","123"))
    monkeypatch.setattr(svc,"valid_config",lambda *_:True)
    monkeypatch.setattr(svc.asyncio,"sleep",AsyncMock())
    db=Mock()
    query=db.table.return_value
    for name in ("select","eq","like","gte","limit","order"):
        getattr(query,name).return_value=query
    query.execute.side_effect=[httpx.RemoteProtocolError("Server disconnected"),SimpleNamespace(data=[]),SimpleNamespace(data=[])]
    monkeypatch.setattr(svc,"get_supabase",lambda:db)
    deliver=AsyncMock()
    monkeypatch.setattr(svc,"deliver",deliver)
    assert asyncio.run(svc.refresh_lifecycles())=={"state":"enabled","updated":0,"sent":0,"asset_errors":{}}
    assert query.execute.call_count==3
    deliver.assert_not_awaited()
