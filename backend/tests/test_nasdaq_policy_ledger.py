from datetime import datetime,timezone,timedelta
from app.services import nasdaq_policy_ledger as l
T=datetime(2026,1,5,14,tzinfo=timezone.utc)
SIGNAL={"direction":"long","entry":100,"entry_limit":101,"stop":95,"targets":[{"price":112}],"expires_at":(T+timedelta(minutes=45)).isoformat()}
def bar(i,low=99,high=102):
    return {"bar_start":(T+i*timedelta(minutes=15)).isoformat(),"open":101,"high":high,"low":low,"close":101}
def test_worst_entry_and_target_only_later():
    rows=[bar(0),bar(1,99,113)]
    r=l.outcome(SIGNAL,T.isoformat(),rows,T+timedelta(hours=1))
    assert r["target_win"] and r["net_r"]>0
    r=l.outcome(SIGNAL,T.isoformat(),[bar(0,99,113)],T+timedelta(hours=1))
    assert r["reason"]=="ambiguous_or_invalidated" and not r["target_win"]
def test_stop_first_and_missing_coverage():
    r=l.outcome(SIGNAL,T.isoformat(),[bar(0),bar(1,94,113)],T+timedelta(hours=1))
    assert r["reason"]=="stop_or_ambiguous" and r["net_r"]<0
    assert l.outcome(SIGNAL,T.isoformat(),[bar(1)],T+timedelta(minutes=40)) is None
    assert l.outcome(SIGNAL,T.isoformat(),[bar(1)],T+timedelta(hours=2))["unknown"]
def test_straddling_bar_not_used():
    frozen=T+timedelta(minutes=1)
    r=l.outcome(SIGNAL,frozen.isoformat(),[bar(0,94,113),bar(1,99,102),bar(2,99,113)],T+timedelta(hours=1))
    assert r["target_win"]
def test_policy_gate_sample_and_drift():
    now=T+timedelta(days=200)
    rows=[{"frozen_at":(T+timedelta(days=i)).isoformat(),"forward":{"target_win":True,"unknown":False,"net_r":1.5}} for i in range(100)]
    assert not l.evidence(rows[:99],now)["eligible"]
    assert l.evidence(rows,now)["eligible"]
    for r in rows[-8:]:r["forward"]={"target_win":False,"unknown":False,"net_r":-1}
    assert not l.evidence(rows,now)["eligible"]
def test_routes_private():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    assert c.get("/api/telegram/admin/nasdaq-validation").status_code==401
    assert c.post("/api/telegram/nasdaq-validation/refresh").status_code==401
