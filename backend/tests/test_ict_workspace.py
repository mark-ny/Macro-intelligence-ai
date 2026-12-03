from app.services.ict_workspace_service import structure_events,gap_zones,zone_status,smt_pair,setup_grade
def bar(i,v):
    return {"datetime":str(i),"open":v,"close":v,"high":v+.4,"low":v-.4}
def test_confirmation_and_inversion():
    bars=[bar(i,v) for i,v in enumerate([100,101,102,105,103,102,101,98,100,101,102,104,106,107,108])]
    assert not structure_events(bars[:11])
    assert structure_events(bars)[-1]["side"]==1
    z=gap_zones([bar(0,100),bar(1,102),bar(2,104),bar(3,99)])
    assert any(x["kind"]=="inverse_FVG" for x in z)
def test_missing_smt_and_unconfirmed_grade():
    assert smt_pair([],[])["state"]=="insufficient_data"
    assert not setup_grade({},[],[],[],{})["eligible"]

def test_peer_symbols_and_sanitized_provider_error():
    import httpx
    from app.services.ict_workspace_service import PEERS,PEER_LABELS,provider_error
    assert PEERS=={"XAUUSD":"SLV","NQ":"SPY"}
    assert "ETF proxy" in PEER_LABELS["XAUUSD"]
    req=httpx.Request("GET","https://example.invalid/?apikey=secret")
    exc=httpx.HTTPStatusError("provider failure",request=req,response=httpx.Response(403,request=req))
    assert provider_error(exc)=="HTTPStatus403"

def test_peer_transient_disconnect_retries_once(monkeypatch):
    import asyncio
    from datetime import datetime, timezone, timedelta
    import httpx
    import respx
    from types import SimpleNamespace
    from app.services import ict_workspace_service as svc
    now=datetime(2026,12,3,tzinfo=timezone.utc)
    monkeypatch.setattr(svc,"get_settings",lambda:SimpleNamespace(twelvedata_api_key="test"))
    values=[{"datetime":(now-timedelta(days=i)).date().isoformat(),"open":"100","high":"101","low":"99","close":"100"} for i in range(1,22)]
    with respx.mock as mock:
        route=mock.get(svc.TIME_SERIES_URL).mock(side_effect=[httpx.RemoteProtocolError("disconnected"),httpx.Response(200,json={"values":values})])
        bars=asyncio.run(svc.fetch_peer_bars("SPY",now))
        assert len(bars)==21
        assert route.call_count==2
        assert route.calls.last.request.url.params["end_date"]=="2026-12-03"
        assert route.calls.last.request.url.params["symbol"]=="SPY"

def test_peer_retry_exhaustion_and_quota_are_not_hidden(monkeypatch):
    import asyncio
    from datetime import datetime,timezone
    import httpx
    import pytest
    import respx
    from types import SimpleNamespace
    from app.services import ict_workspace_service as svc
    now=datetime(2026,12,3,tzinfo=timezone.utc)
    monkeypatch.setattr(svc,"get_settings",lambda:SimpleNamespace(twelvedata_api_key="test"))
    with respx.mock as mock:
        route=mock.get(svc.TIME_SERIES_URL).mock(side_effect=httpx.RemoteProtocolError("disconnected"))
        with pytest.raises(httpx.RemoteProtocolError):
            asyncio.run(svc.fetch_peer_bars("SPY",now))
        assert route.call_count==2
    with respx.mock as mock:
        route=mock.get(svc.TIME_SERIES_URL).mock(return_value=httpx.Response(429))
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(svc.fetch_peer_bars("SPY",now))
        assert route.call_count==1
    with respx.mock as mock:
        route=mock.get(svc.TIME_SERIES_URL).mock(return_value=httpx.Response(200,json={"status":"error","code":429}))
        with pytest.raises(svc.MarketFeedError) as exc:
            asyncio.run(svc.fetch_peer_bars("SPY",now))
        assert svc.provider_error(exc.value)=="ProviderRateLimited"
        assert route.call_count==1
