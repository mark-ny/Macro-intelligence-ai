from datetime import date,timedelta
from app.services.market_replay_service import replay_step,thesis,simulate
def bars(n=250):
    return [{"datetime":(date(2020,1,1)+timedelta(days=i)).isoformat(),"open":100+i*.05,"high":101+i*.05,"low":99+i*.05,"close":100+i*.05} for i in range(n)]
def test_replay_never_uses_future():
    a=bars();b=bars()
    for x in b[201:]:
        for k in ("open","high","low","close"):x[k]*=9
    assert replay_step(a,200,0)==replay_step(b,200,0)
    r=replay_step(a,200,1)
    assert r["as_of"]==a[201]["datetime"]
    assert all(c["datetime"]<=r["as_of"] for c in r["bars"])
def test_replay_abstains_without_confirmation():
    assert thesis(bars(30))["bias"]=="neutral"
    r=simulate(bars(),180,240)
    assert r["equity"]==10000 and r["signals"]==0

def test_replay_simulation_reveals_only_observed_outcomes():
    r=replay_step(bars(),200,2)
    assert r["simulation"]["realized_equity"]==10000
    assert r["simulation"]["journal"]==[]
    assert r["simulation"]["active"] is None

def test_shared_simulation_cache_preserves_results(monkeypatch):
    from app.services import market_replay_service as r
    from math import sin
    data=bars(850)
    for i,b in enumerate(data):
        p=100+i*.03+6*sin(i/6)+3*sin(i/17)
        b.update(open=p,close=p,high=p+1,low=p-1)
    # Compare cached and uncached strategy runs against the original full
    # prefix calculation. Directional choices, fills and equity must match.
    expected={s:r.simulate(data,180,400,s) for s in r.STRATEGIES}
    original=r.simulation_thesis
    def full(b,i,cache):
        return r.thesis(b[:i+1])
    monkeypatch.setattr(r,"simulation_thesis",full)
    assert {s:r.simulate(data,180,400,s) for s in r.STRATEGIES}==expected
    monkeypatch.setattr(r,"simulation_thesis",original)
    shared={}
    assert {s:r.simulate(data,180,400,s,analysis_cache=shared) for s in r.STRATEGIES}==expected
    assert len(shared)<=220

def test_no_structure_shortcut_skips_expensive_timeframes(monkeypatch):
    from app.services import market_replay_service as r
    def forbidden(*args,**kwargs):raise AssertionError("No confirmed structure")
    monkeypatch.setattr(r,"thesis",forbidden)
    data=bars(300)
    cache={}
    assert r.simulate(data,180,290,analysis_cache=cache)["signals"]==0
    assert cache and all(v is None for v in cache.values())
