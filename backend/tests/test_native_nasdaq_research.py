from types import SimpleNamespace
from unittest.mock import Mock
from datetime import datetime,timezone
import pytest
from app.services import tickerall_service as feed,nasdaq_broker_learning as nq,gold_broker_learning as gold

def settings(enabled=True,nasdaq="NAS100m"):
    return SimpleNamespace(tickerall_gold_symbol="GOLDm",tickerall_nasdaq_symbol=nasdaq,tickerall_nasdaq_research_enabled=enabled)

def test_nasdaq_is_opt_in_and_cannot_alias_gold(monkeypatch):
    s=settings(False)
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(nq,"get_settings",lambda:s)
    assert feed.symbols()==["GOLDm"] and not nq.symbol()
    s.tickerall_nasdaq_research_enabled=True
    assert feed.symbols()==["GOLDm","NAS100m"] and nq.symbol()=="NAS100m"
    s.tickerall_nasdaq_symbol="GOLDm"
    assert not nq.symbol()
    with pytest.raises(feed.FeedError):feed.symbols()

def test_nasdaq_never_reads_gold_or_proxy(monkeypatch):
    read=Mock(return_value=[])
    monkeypatch.setattr(gold,"read",read)
    assert nq.load("NAS100m")=={"M15":[],"H1":[],"H4":[]}
    assert all(c.kwargs=={"instrument":"NAS100m"} for c in read.call_args_list)
    assert nq.VERSION!=gold.VERSION

def test_evolution_never_selects_on_holdout(monkeypatch):
    calls=[]
    def sim(bars,events,rule,start,end):
        calls.append((start,end))
        return {"trades":4,"net_sum_pct":1.,"unresolved":0}
    monkeypatch.setattr(gold,"simulate",sim)
    result=gold.evolve_rules([{}]*1500,{},840)
    assert result["selected"] is not None and not result["automatic_promotion"]
    assert max(b for a,b in calls)<=840
    assert len(calls)==len(gold.GRID)*3
    monkeypatch.setattr(gold,"simulate",lambda *a:{"trades":4,"net_sum_pct":-1.,"unresolved":0})
    assert gold.evolve_rules([{}]*1500,{},840)["selected"] is None

def test_nasdaq_routes_private():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    assert c.get("/api/broker-data/admin/nasdaq-learning").status_code==401
    assert c.post("/api/broker-data/admin/nasdaq-learning/refresh").status_code==401


def test_provider_get_retries_only_transient(monkeypatch):
    import asyncio,httpx
    from unittest.mock import AsyncMock
    monkeypatch.setattr(feed,"configured",lambda:True)
    monkeypatch.setattr(feed,"get_settings",lambda:SimpleNamespace(tickerall_api_key="fixture"))
    monkeypatch.setattr(feed.asyncio,"sleep",AsyncMock())
    outcomes=[httpx.RemoteProtocolError("disconnect"),httpx.Response(200,json={"ok":True})]
    calls=[]
    class Client:
        def __init__(self,**kwargs):
            assert kwargs["follow_redirects"] is False
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def get(self,url,**kwargs):
            calls.append(url)
            x=outcomes.pop(0)
            if isinstance(x,Exception):raise x
            return x
    monkeypatch.setattr(feed.httpx,"AsyncClient",Client)
    assert asyncio.run(feed.get("/v1/accounts"))=={"ok":True}
    assert len(calls)==2
    outcomes[:]=[httpx.Response(429),httpx.Response(200,json={})];calls.clear()
    with pytest.raises(feed.FeedError,match="HTTPStatus429"):asyncio.run(feed.get("/v1/accounts"))
    assert len(calls)==1

def test_native_models_share_training_lock():
    assert nq.LOCK is gold.LOCK
