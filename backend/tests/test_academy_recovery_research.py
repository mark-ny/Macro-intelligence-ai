from datetime import datetime,timezone,timedelta,date
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services import academy_intermarket as inter, trading_academy_service as academy, tickerall_service as feed, marginpad_paper as paper, marginpad_context_sequential as ctx, marginpad_replay as replay
from app.services import marginpad_learning as native

T=datetime(2026,1,5,16,tzinfo=timezone.utc)
def test_matched_peer_experiment_is_causal():
    p=[];b=[]
    for i in range(200):
        d=(date(2025,1,1)+timedelta(days=i)).isoformat()
        p.append({"datetime":d,"close":100+i*.2})
        b.append({"date":d,"close":100+i*.3})
    result=inter.fit(p,b)
    assert result["state"]=="evaluated" and result["holdout_examples"]>=30
    assert result["train_end"]<result["holdout_start"]
    changed=[dict(x) for x in b]
    for x in changed[-20:]:x["close"]*=2
    second=inter.fit(p,changed)
    assert result["training_hash"]==second["training_hash"] and result["policy"]==second["policy"]
    assert inter.fit(p,b[:20])["state"]=="collecting_history"

def test_curriculum_real_gates_not_hardcoded():
    e={"skills":{"validated_bars":800,"structure_events":1,"liquidity_targets":1,"arrays":1,"strong_displacement":1,"timeframes":{"weekly":{},"monthly":{}}},"development":{"s":{"closed":20}},"holdout_gate":True}
    forward={"status":"review_required","non_overlapping":60,"minimum_windows":60}
    peer={"state":"evaluated","examples":150,"holdout_examples":40}
    seq={"history":[{"forward":{"status":"review_required","steps":30,"evaluation_hash":"frozen"}}],"forward_cohorts":1,"forward_steps":30}
    assert [s["status"] for s in academy.curriculum(e,forward,None,150,peer,seq,True)]==["passed"]*10
    assert academy.curriculum(e,forward,None,150,peer,seq,False)[-1]["status"]=="in_progress"
    e["holdout_gate"]=False
    assert academy.curriculum(e,forward,None,150,peer,seq,True)[7]["status"]=="in_progress"
    assert academy.curriculum(e,forward,None,150,peer,seq,True)[8]["status"]=="locked"

@pytest.mark.asyncio
async def test_recovery_opt_in_and_demo_guard(monkeypatch):
    monkeypatch.setattr(feed,"get_settings",lambda:SimpleNamespace(tickerall_account_id="demo",tickerall_auto_reconnect_enabled=False,tickerall_demo_investor_password=""))
    monkeypatch.setattr(feed,"get",AsyncMock(return_value=[{"id":"demo","broker":"mt5","isDemo":True,"hot":False}]))
    with pytest.raises(feed.FeedError,match="BrokerSessionCold"):await feed.account()
    monkeypatch.setattr(feed,"get",AsyncMock(return_value=[{"id":"demo","broker":"mt5","isDemo":False,"hot":False}]))
    with pytest.raises(feed.FeedError,match="VerifiedMT5DemoRequired"):await feed.account()

@pytest.mark.asyncio
async def test_reconnect_verifies_roster_and_never_repeats_post(monkeypatch):
    s=SimpleNamespace(tickerall_account_id="demo",tickerall_auto_reconnect_enabled=True,tickerall_demo_investor_password="fixture-secret",tickerall_api_key="fixture-key")
    monkeypatch.setattr(feed,"get_settings",lambda:s)
    monkeypatch.setattr(feed,"RECOVERY",{"state":"idle","next_attempt":0.,"failures":0})
    cold={"id":"demo","broker":"mt5","isDemo":True,"hot":False};hot={**cold,"hot":True}
    monkeypatch.setattr(feed,"get",AsyncMock(side_effect=[[cold],[cold],[hot],[hot]]))
    post=AsyncMock(return_value=SimpleNamespace(status_code=200))
    class Client:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,*a,**k):return await post(*a,**k)
    monkeypatch.setattr(feed.httpx,"AsyncClient",Client)
    assert (await feed.account())["hot"]
    assert (await feed.account())["hot"]
    post.assert_awaited_once()
    assert post.await_args.args[0].endswith("/demo/reconnect")
    assert "fixture-secret" not in str(feed.recovery_status())

def test_paper_risk_and_unknown_pause():
    s={"entry_limit":100,"stop":99}
    size=paper.size(s,10000)
    assert size["planned_risk_usd"]<=50 and size["notional_usd"]<=1000
    r={"frozen_at":T.isoformat(),"artifact":size,"forward":{"reason":"target","unknown":False,"net_r":2}}
    assert paper.ledger([r])["equity_known_usd"]>10000
    unknown={**r,"forward":{"reason":"coverage_unknown","unknown":True,"net_r":None}}
    result=paper.ledger([unknown])
    assert result["paused"] and result["unknown"]==1 and result["equity_known_usd"]==10000

def test_context_features_never_read_future_snapshot(monkeypatch):
    import numpy as np
    stamps=[T,T+timedelta(minutes=15)]
    monkeypatch.setattr(native,"features",lambda f:(np.array([100,101]),stamps,[(2,2,2,0)]*2,[1,1]))
    row={"frozen_at":(T+timedelta(minutes=20)).isoformat(),"artifact":{"snapshots":{"long-short":{"state":"observed","as_of":T.isoformat(),"values":{"btc_long_pct":80}}}}}
    data,days=ctx.features({},[row])
    assert data[2][0][0]==0 and data[2][1][0]==3 and days==1
    row["artifact"]["snapshots"]["long-short"]["as_of"]=(T+timedelta(hours=2)).isoformat()
    data,days=ctx.features({},[row])
    assert data[2][1][0]==0 and days==0

def test_new_private_routes_reject_unauthenticated():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    for path in ("paper","radar","replay","context-sequential"):
        assert c.get("/api/marginpad/admin/"+path).status_code==401
    assert c.post("/api/lab/admin/academy/NQ/review",json={"note":"Independent review fixture"}).status_code==401


def test_calendar_date_only_guard_and_quote_gate():
    from app.services.research_news_guard import classify
    from app.services.marginpad_alerts import quote_valid
    assert not classify([],T)["allowed"]
    assert not classify([{"importance":"high","scheduled_at":T.date().isoformat(),"release_name":"CPI"}],T)["allowed"]
    assert classify([{"importance":"high","scheduled_at":(T+timedelta(days=1)).date().isoformat()}],T)["allowed"]
    s={"direction":"long","entry":100,"entry_limit":101,"stop":98,"targets":[{"price":106}],"expires_at":(T+timedelta(minutes=10)).isoformat()}
    quote={"state":"recent","price":100.5,"as_of":T.isoformat()}
    assert quote_valid(s,quote,T)
    assert not quote_valid(s,{**quote,"price":107},T)
    assert not quote_valid(s,quote,T+timedelta(seconds=31))

def test_price_acceptance_not_volume_and_shocks():
    from app.services.marginpad_research_report import profile,scenarios
    result=profile([{"open":100,"close":101,"low":99,"high":102}]*30)
    assert len(result["bins"])==24 and all(b["bar_intersections"]==30 for b in result["bins"])
    assert "Not traded volume" in result["methodology"]
    assert scenarios(100)[0]["hypothetical_price"]==98
