import httpx
import pytest
from unittest.mock import Mock
from app import database as db


def test_shared_transport_uses_http1_and_preserves_auth_schema(monkeypatch):
    factory=Mock()
    monkeypatch.setattr(db,"ResilientReadSession",factory)
    db.StablePostgrestClient("https://example.invalid/rest/v1",headers={"Authorization":"Bearer test","apikey":"test"},schema="private")
    kwargs=factory.call_args.kwargs
    assert kwargs["http1"] is True and kwargs["http2"] is False
    assert kwargs["verify"] is True
    assert kwargs["follow_redirects"] is False
    assert kwargs["headers"]["Authorization"]=="Bearer test"
    assert kwargs["headers"]["Accept-Profile"]=="private"
    assert kwargs["headers"]["Content-Profile"]=="private"


def test_read_retry_does_not_replay_mutations(monkeypatch):
    monkeypatch.setattr(db,"sleep",lambda _:None)
    request=httpx.Request("GET","https://example.invalid")
    result=httpx.Response(200,request=request)
    base=Mock(side_effect=[httpx.RemoteProtocolError("closed"),result])
    monkeypatch.setattr(db.SyncClient,"request",base)
    with db.ResilientReadSession() as session:
        assert session.request("GET",str(request.url)) is result
        assert base.call_count==2
        for method in ("POST","PATCH","DELETE","PUT"):
            base.reset_mock()
            base.side_effect=httpx.RemoteProtocolError("closed")
            with pytest.raises(httpx.RemoteProtocolError):
                session.request(method,str(request.url))
            assert base.call_count==1
        base.reset_mock()
        base.side_effect=httpx.RemoteProtocolError("closed")
        with pytest.raises(httpx.RemoteProtocolError):
            session.request("HEAD",str(request.url))
        assert base.call_count==2


def test_supabase_client_builds_stable_postgrest():
    # Constructor only: no network call or real credentials.
    client=db.StableSupabaseClient.create("https://example.invalid","test.key.value")
    assert isinstance(client.postgrest,db.StablePostgrestClient)
    assert client.postgrest.session.headers["apikey"]=="test.key.value"
    client.postgrest.aclose()


def test_macro_upsert_retries_same_keyed_batch(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from app.services import macro_indicators_service as svc
    monkeypatch.setattr(svc.asyncio,"sleep",AsyncMock())
    client=Mock()
    upsert=client.table.return_value.upsert
    upsert.return_value.execute.side_effect=[httpx.RemoteProtocolError("closed"),None]
    rows=[{"series":"RRPONTSYD","date":"2026-12-02","value":1.0}]
    asyncio.run(svc.store_observations(client,rows))
    assert upsert.call_count==2
    assert all(call.args==(rows,) and call.kwargs=={"on_conflict":"series,date"} for call in upsert.call_args_list)
    upsert.reset_mock()
    upsert.return_value.execute.side_effect=httpx.RemoteProtocolError("closed")
    with pytest.raises(httpx.RemoteProtocolError):
        asyncio.run(svc.store_observations(client,rows))
    assert upsert.call_count==2
