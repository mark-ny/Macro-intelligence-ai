from fastapi.testclient import TestClient
from app.main import app

def test_admin_and_refresh_protected():
    client=TestClient(app)
    assert client.get("/api/lab/admin/status").status_code==401
    assert client.post("/api/lab/research/refresh").status_code==401
    assert client.post("/api/intelligence/intraday/refresh").status_code==401
    assert client.get("/api/telegram/admin/status").status_code==401
    assert client.post("/api/telegram/admin/test").status_code==401
    assert client.post("/api/telegram/refresh").status_code==401
    assert client.get("/api/telegram/admin/lifecycle").status_code==401
    assert client.post("/api/telegram/admin/register-webhook").status_code==401
    assert client.post("/api/telegram/lifecycle/refresh").status_code==401
    assert client.post("/api/telegram/reports/refresh").status_code==401
    assert client.post("/api/telegram/webhook",json={}).status_code==401
    assert client.post("/api/lab/continuous-learning/NQ/refresh").status_code==401
    assert client.post("/api/intelligence/fast-scan/refresh").status_code==401
    assert client.post("/api/lab/intraday-learning/NQ/refresh").status_code==401
    assert client.post("/api/lab/admin/shadow-model/NQ",json={"operation":"rollback","note":"test review","expected_revision":0}).status_code==401
    assert client.get("/api/broker-data/admin/status").status_code==401
    assert client.get("/api/broker-data/admin/discover").status_code==401
    assert client.get("/api/broker-data/admin/candles?symbol=GOLD").status_code==401
    assert client.get("/api/broker-data/admin/stream").status_code==401
    assert client.post("/api/broker-data/admin/backfill?symbol=GOLD").status_code==401
    assert client.post("/api/broker-data/refresh").status_code==401
    assert client.get("/api/broker-data/admin/learning").status_code==401
    assert client.post("/api/broker-data/learning/refresh").status_code==401
    assert client.post("/api/broker-data/admin/learning/refresh").status_code==401
    assert client.get("/api/broker-data/admin/radar").status_code==401
    assert client.get("/api/broker-data/admin/account").status_code==401
    assert client.get("/api/broker-data/admin/paper").status_code==401
    assert client.post("/api/broker-data/admin/paper/control",json={"paused":False,"expected_revision":0}).status_code==401
    result=client.get("/api/health")
    assert result.status_code==200
    assert result.headers["x-content-type-options"]=="nosniff"
    assert result.headers["x-frame-options"]=="DENY"
