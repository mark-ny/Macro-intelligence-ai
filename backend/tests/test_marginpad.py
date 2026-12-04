from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import numpy as np
import pytest
from app.services import marginpad_service as mp,marginpad_learning as learning,marginpad_derivatives as derivatives,marginpad_context_learning as context,marginpad_comparison as comparison,marginpad_validation as validation,tickerall_service as feed

T=datetime(2026,1,5,16,tzinfo=timezone.utc)

def test_index_mapping_and_dataset_separation(monkeypatch):
    settings=SimpleNamespace(marginpad_enabled=True,marginpad_nasdaq_symbol="NAS100",tickerall_account_id="fixture",tickerall_gold_symbol="GOLDm",tickerall_nasdaq_symbol="NAS100m",tickerall_nasdaq_research_enabled=True)
    monkeypatch.setattr(mp,"get_settings",lambda:settings)
    monkeypatch.setattr(feed,"get_settings",lambda:settings)
    assert mp.enabled() and mp.symbol()=="NAS100" and mp.dataset()!=feed.dataset()
    assert feed.symbols()==["GOLDm"]
    settings.marginpad_nasdaq_symbol="BTC"
    assert not mp.enabled() and not mp.symbol()

def candle(t,close=100.):
    return {"time":int(t.timestamp()),"open":close,"high":close+1,"low":close-1,"close":close,"vol":10.5}

def test_completed_candles_and_pagination():
    p=[candle(T-timedelta(minutes=15)),candle(T)]
    result=mp.normalize(p,"M15",T)
    assert len(result)==1 and result[0]["tick_volume"] is None
    with pytest.raises(mp.MarginError,match="PaginationNotHonored"):mp.normalize(p,"M15",T,T-timedelta(minutes=30))
    with pytest.raises(mp.MarginError,match="ConflictingCandles"):mp.normalize([p[0],candle(T-timedelta(minutes=15),101)],"M15",T)

def test_context_preserves_missing_and_estimates():
    data={"ok":True,"data":{"ts":int(T.timestamp()*1000),"coins":[]}}
    assert derivatives.summary("funding",data,T)["state"]=="unavailable"
    p={"symbol":"BTC","model":True,"updatedAt":int(T.timestamp()*1000),"clusters":[{"price":100,"side":"long_liquidated","est_notional":200}]}
    row=derivatives.summary("clusters",p,T)
    assert row["values"]["estimated_clusters"][0]["est_notional"]==200
    assert context.contexts({"clusters":row})["estimated_cluster_skew"]=="long_heavy"
    with pytest.raises(mp.MarginError):derivatives.summary("clusters",{**p,"model":False},T)

def bars(n,mins,start=T):
    return [{"datetime":(start+i*timedelta(minutes=mins)).isoformat(),"open":100+i*.03,"high":101+i*.03,"low":99+i*.03,"close":100+i*.03,"spread":None} for i in range(n)]

def test_marginpad_causal_features_and_warmup():
    f={"M15":bars(200,15),"H1":bars(50,60),"H4":bars(13,240)}
    other={**f,"H1":[dict(b) for b in f["H1"]]}
    for b in other["H1"][40:]:b["close"]*=10
    a=learning.features(f);b=learning.features(other)
    assert a[2][:160]==b[2][:160] and a[3][:160]==b[3][:160]
    assert any(x is not None for x in a[2])
    assert validation.candidate(f,{"q":np.zeros(learning.SHAPE).tolist(),"rule":{"model":"ote"}},T+timedelta(days=5)) is None

def test_context_reward_weights_are_real_and_separate():
    snapshots=[];prices=[]
    for i in range(70):
        t=T+timedelta(days=i)
        snapshots.append({"frozen_at":t.isoformat(),"artifact":{"snapshots":{"long-short":{"state":"observed","as_of":t.isoformat(),"values":{"btc_long_pct":80}},"liquidations":{"state":"observed","as_of":t.isoformat(),"values":{"btc_long_usd":100,"btc_short_usd":1}}}}})
        prices.extend(bars(5,15,t))
    result=context.fit(snapshots,prices)
    assert result["examples"]==70 and result["training_examples"]==49
    assert result["reward_learning"]["updates"]>0
    assert result["weights"]["positioning"]["long_crowded"][0]!=0

def test_comparison_never_pairs_unaligned_prices():
    assert comparison.paired_returns(bars(30,15),bars(30,15,T+timedelta(minutes=5)))["samples"]==0
    assert comparison.paired_returns(bars(30,15),bars(30,15))["samples"]==29

def test_private_marginpad_routes_and_refresh_auth():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    for path in ("status","candles","discover","quote","learning","derivatives","context","validation","comparison"):
        r=c.get("/api/marginpad/admin/"+path)
        assert r.status_code==401 and r.headers["cache-control"]=="no-store"
    for path in ("refresh","learning/refresh","derivatives/refresh","validation/refresh","admin/collect"):
        assert c.post("/api/marginpad/"+path).status_code==401


@pytest.mark.asyncio
async def test_missing_higher_frame_bootstraps_without_waiting(monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setattr(mp,"get_settings",lambda:SimpleNamespace(marginpad_enabled=True,marginpad_nasdaq_symbol="NAS100",marginpad_history_enabled=True))
    # Even hourly slot normally refreshes H1 only.
    monkeypatch.setattr(mp,"now",lambda:datetime(2026,1,5,16,tzinfo=timezone.utc))
    monkeypatch.setattr(mp,"missing_learning_frames",lambda:["H4"])
    collect=AsyncMock(return_value={"state":"stored","count":12})
    monkeypatch.setattr(mp,"collect",collect)
    result=await mp.scheduled()
    assert result["state"]=="updated"
    assert {call.args for call in collect.await_args_list}=={("M15","recent"),("H1","recent"),("H4","recent")}

@pytest.mark.asyncio
async def test_invalid_optional_key_does_not_block_public_history(monkeypatch):
    from unittest.mock import AsyncMock
    settings=SimpleNamespace(marginpad_enabled=True,marginpad_nasdaq_symbol="NAS100",marginpad_api_key="private-test-value",
        marginpad_history_enabled=True,marginpad_derivatives_enabled=True,marginpad_requests_per_minute=12,
        tickerall_nasdaq_research_enabled=False,nasdaq_validated_alerts_enabled=False)
    monkeypatch.setattr(mp,"get_settings",lambda:settings)
    discover=AsyncMock(side_effect=mp.MarginError("HTTPStatus401"))
    monkeypatch.setattr(mp,"discover",discover)
    assert await mp.verify()
    discover.assert_not_awaited()
    monkeypatch.setattr(mp,"quote",AsyncMock(return_value={"state":"unavailable","price":None,"diagnostic":"QuoteConflict409"}))
    monkeypatch.setattr(mp,"rows",lambda *a:[{"datetime":T.isoformat(),"close":100}])
    r=await mp.connection_check()
    assert r["api_key_configured"] and r["catalogue"]=="HTTPStatus401"
    assert r["last_completed_reference"]["live"] is False and r["quote"]["price"] is None
    assert "private-test-value" not in str(r)

def test_readiness_routes_require_authorization():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    for path,method in [("/api/marginpad/admin/connection",c.get),("/api/marginpad/readiness/refresh",c.post)]:
        r=method(path)
        assert r.status_code==401 and r.headers["cache-control"]=="no-store"


@pytest.mark.asyncio
async def test_market_closed_is_not_a_live_quote(monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setattr(mp,"get_settings",lambda:SimpleNamespace(marginpad_enabled=True,marginpad_nasdaq_symbol="NAS100"))
    monkeypatch.setattr(mp,"get",AsyncMock(side_effect=mp.MarginError("MarketClosed")))
    result=await mp.quote()
    assert result=={"state":"market_closed","price":None,"diagnostic":"MarketClosed","executable":False}


def test_context_specialist_only_uses_recent_observed_inputs():
    def row(at):
        return {"state":"observed","as_of":at.isoformat(),"values":{"btc_long_pct":80}}
    assert context.observed_snapshot({"long-short":row(T)},T)["long-short"]["values"]["btc_long_pct"]==80
    for at in (T+timedelta(seconds=1),T-timedelta(hours=1,seconds=1)):
        assert context.observed_snapshot({"long-short":row(at)},T)=={}
    assert context.observed_snapshot({"long-short":{"state":"observed","values":{"btc_long_pct":80}}},T)=={}
    prices=bars(5,15,T)
    snapshots=[{"frozen_at":T.isoformat(),"artifact":{"snapshots":{"long-short":row(T+timedelta(seconds=1))}}}]
    assert context.fit(snapshots,prices)["examples"]==0

def test_signal_monitor_suspends_stale_and_deteriorating_policy():
    def rows(wins=30,offset=0):
        return [{"frozen_at":(T-timedelta(days=offset+29-i)).isoformat(),
                 "forward":{"target_win":i<wins,"unknown":False,"net_r":2 if i<wins else -2,
                            "reason":"target" if i<wins else "stop"}} for i in range(30)]
    good=validation.deterioration(rows(),T)
    assert good["alert_allowed"] and good["state"]=="stable"
    assert good["calibration_state"]=="not_available_no_frozen_probability"
    assert "stale_evidence" in validation.deterioration(rows(offset=15),T)["reasons"]
    bad=validation.deterioration(rows(wins=24),T)
    assert not bad["alert_allowed"] and "recent_drawdown_limit" in bad["reasons"]
    assert not validation.deterioration(rows()[:10],T)["alert_allowed"]
    future={"frozen_at":(T+timedelta(days=1)).isoformat(),"forward":{"target_win":False,"net_r":-99}}
    assert validation.deterioration(rows()+[future],T)==good
    data=rows()
    data[-1]["forward"]["net_r"]=float("nan")
    assert "invalid_outcome" in validation.deterioration(data,T)["reasons"]
