from datetime import datetime, timedelta, timezone
import pytest
from app.services import broker_research_diagnostics as d
from fastapi.testclient import TestClient
from app.main import app

def test_sizing_rounds_down_and_includes_costs():
    result=d.position_size(10000,0.5,2000,1995,100,0.01,0.01,10,10)
    assert result["lots"]==0.09
    assert result["planned_loss_usd"]<=50
    assert result["risk_budget_usd"]==50
    assert result["direction"]=="long"

def test_sizing_abstains_below_minimum_and_rejects_invalid():
    assert d.position_size(100,0.5,2000,2005,100,.01,.01,10,10)["lots"]==0
    with pytest.raises(ValueError):
        d.position_size(10000,3,2000,1995,100,.01,.01,10,10)
    with pytest.raises(ValueError):
        d.position_size(10000,.5,2000,2000,100,.01,.01,10,10)

def test_coverage_distinguishes_discontinuity_not_verified_missing():
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    bars=[{"datetime":(t+timedelta(minutes=i)).isoformat()} for i in (0,15,60)]
    r=d.coverage(bars,900,t+timedelta(minutes=90))
    assert r["discontinuities"]==1
    assert r["recent_gaps"][0]["possible_missing_intervals"]==2
    assert r["session_calendar_verified"] is False
    assert r["latest_completed_age_seconds"]==900
    with pytest.raises(ValueError):
        d.coverage(bars+bars,900,t)

def test_bootstrap_is_deterministic_and_bounded():
    assert d.block_bootstrap([1]*99)["state"]=="insufficient_observations"
    r=d.block_bootstrap([-1.0]*100)
    assert r==d.block_bootstrap([-1.0]*100)
    assert r["paths"]==200
    assert r["drawdown_p95_pct"]==100
    assert r["negative_path_fraction"]==1

def test_replay_excludes_incomplete_bar(monkeypatch):
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    monkeypatch.setattr(d.feed,"configured",lambda:True)
    monkeypatch.setattr(d.feed,"symbols",lambda:["XAUUSDm"])
    monkeypatch.setattr(d.feed,"now",lambda:t+timedelta(hours=4))
    rows=[{"bar_start":(t+timedelta(minutes=i)).isoformat(),"open":2000,"high":2001,"low":1999,"close":2000} for i in (0,15,30,45)]
    class Query:
        def select(self,*a):return self
        def lte(self,key,cutoff):
            self.rows=[row for row in rows if row[key]<=cutoff]
            return self
        def order(self,*a,**k):self.rows.reverse();return self
        def limit(self,*a):return self
        def execute(self):return type("Result",(),{"data":self.rows})()
        def table(self,*a):return self
    monkeypatch.setattr(d,"get_supabase",lambda:Query())
    monkeypatch.setattr(d.feed,"filt",lambda q,*a:q)
    r=d.replay("XAUUSDm","M15",t+timedelta(minutes=40))
    assert [x["datetime"] for x in r["bars"]]==[rows[0]["bar_start"],rows[1]["bar_start"]]
    with pytest.raises(ValueError):
        d.replay("XAUUSDm","M15",t+timedelta(days=1))

def test_new_research_routes_are_private():
    client=TestClient(app)
    for path in ("coverage?symbol=XAUUSDm","replay?symbol=XAUUSDm&cursor=2026-01-01T00:00:00Z"):
        r=client.get("/api/broker-data/admin/"+path)
        assert r.status_code==401
        assert r.headers["cache-control"]=="no-store"
    assert client.post("/api/broker-data/admin/position-size",json={}).status_code==401


def test_shared_cursor_uses_exactly_three_native_frames(monkeypatch):
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    monkeypatch.setattr(d.feed,"now",lambda:t)
    calls=[]
    def replay(symbol,frame,cursor):
        calls.append((symbol,frame,cursor))
        return {"bars":[],"cursor":cursor.isoformat()}
    monkeypatch.setattr(d,"replay",replay)
    out=d.synchronized_replay("XAUUSDm",t)
    assert list(out["frames"])==["M15","H1","H4"]
    assert calls==[("XAUUSDm",f,t) for f in ("M15","H1","H4")]
    with pytest.raises(ValueError):d.synchronized_replay("XAUUSDm",t+timedelta(seconds=1))

def test_portfolio_stale_mark_never_becomes_zero_pnl():
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    state={"equity":10000,"day_start_equity":10000,"day":"2026-01-01","unknown":2,
           "active":{"entry":2000,"units":.5,"risk_usd":50,"last_observed_at":t.isoformat(),"unrealized_pnl":-25}}
    r=d.portfolio_risk(state,False,t+timedelta(seconds=10))
    assert r["marked_equity"]==9975 and r["remaining_marked_loss_budget"]==175
    assert r["entry_notional_pct"]==10 and r["planned_risk_pct"]==.5
    stale=d.portfolio_risk(state,False,t+timedelta(seconds=46))
    assert stale["state"]=="stale_mark" and stale["marked_equity"] is None
    assert stale["remaining_marked_loss_budget"] is None

def test_recent_journal_keeps_unknown_outcomes_distinct():
    a={"event_id":"a","kind":"closed","payload":{"model":"ote","entry_regime":"aligned_normal","pnl":50,"risk_usd":25,"reason":"target"}}
    b={"event_id":"b","kind":"coverage_unknown","payload":{"model":"ote","entry_regime":"aligned_normal","pnl":None}}
    c={"event_id":"c","kind":"closed","payload":{"model":"ote","entry_regime":"aligned_normal","pnl":-25,"risk_usd":25,"reason":"stop"}}
    r=d.journal_summary([a,b,c,a])
    assert r["outcomes"]==3 and r["unknown"]==1 and r["known_net_pnl_usd"]==25
    assert r["target_success_rate"]==1/3 and r["mean_known_r"]==.5
    assert r["groups"][0]["known"]==2

def test_sync_and_diagnostics_routes_are_private():
    client=TestClient(app)
    for path in ("synchronized-replay?symbol=XAUUSDm&cursor=2026-01-01T00:00:00Z","paper/diagnostics"):
        r=client.get("/api/broker-data/admin/"+path)
        assert r.status_code==401 and r.headers["cache-control"]=="no-store"
