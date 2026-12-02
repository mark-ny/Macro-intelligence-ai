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
