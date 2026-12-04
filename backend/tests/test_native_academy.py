from datetime import datetime,timezone,timedelta
import numpy as np
from app.services import native_academy as a
from app.services import gold_broker_learning as engine
from app.services.intraday_learning_service import SHAPE

def test_native_windows_reserve_level9_and_never_overlap(monkeypatch):
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    stamps=[t+timedelta(minutes=15*i) for i in range(1+engine.FUTURE+a.BARS*a.WINDOWS+3)]
    bars=[{"datetime":d.isoformat(),"open":100,"high":101,"low":99,"close":100} for d in stamps]
    def features(frames):
        n=len(frames["M15"])
        return np.ones(n),stamps[:n],[(2,2,2,0)]*n,[1]*n
    art={"q":np.zeros(SHAPE).tolist()}
    monkeypatch.setattr(engine,"evaluate",lambda d,b,q,s,e:{"candidate_mean_pct":.1,"baseline_mean_pct":.01,"valid_steps":16,"exposed_steps":16})
    report=a.windows({"M15":bars},features,art,t.isoformat())
    assert report["windows"]==60 and report["state"]=="review_required"
    assert report["samples"][0]["start"]==stamps[1+engine.FUTURE].isoformat()
    assert all(x["end"]<y["start"] for x,y in zip(report["samples"],report["samples"][1:]))
    partial=a.windows({"M15":bars[:1+engine.FUTURE+17]},features,art,t.isoformat())
    assert partial["windows"]==1 and partial["state"]=="collecting_forward"
    assert partial["samples"]==report["samples"][:1]

def test_native_windows_do_not_award_flat_policy():
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    n=1+engine.FUTURE+a.BARS*a.WINDOWS
    stamps=[t+timedelta(minutes=15*i) for i in range(n)]
    bars=[{"datetime":d.isoformat(),"open":100,"high":101,"low":99,"close":100,"spread":None} for d in stamps]
    d=lambda f:(np.full(n,100.),stamps,[(1,1,1,0)]*n,[0]*n)
    result=a.windows({"M15":bars},d,{"q":np.zeros(SHAPE).tolist()},t.isoformat())
    assert result["windows"]==60 and result["state"]=="no_demonstrated_edge"
    assert result["exposed_steps"]==0

def test_native_review_private():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    assert c.get("/api/lab/admin/native-academy/gold").status_code==401
    assert c.post("/api/lab/admin/native-academy/nasdaq/review",json={"note":"Independent reviewed evidence"}).status_code==401
    assert c.post("/api/lab/native-academy/refresh").status_code==401
