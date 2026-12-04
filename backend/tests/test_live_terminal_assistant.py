from datetime import datetime,timezone,timedelta
from unittest.mock import AsyncMock
import json
import pytest
from app.services.forming_candles import FormingCandles
from app.services import terminal_live_service as live,telegram_management_service as management,telegram_assistant_service as assistant,chat_service

T=datetime(2026,12,4,12,tzinfo=timezone.utc)
def test_provisional_candles_aggregate_only_real_observations():
    b=FormingCandles()
    for offset,price in [(1,100),(5,103),(8,99),(10,101)]:
        t=T+timedelta(seconds=offset);assert b.ingest("GOLD",t,price,t)
    r=b.snapshot(T+timedelta(seconds=11))["GOLD"]["M1"]
    assert (r["open"],r["high"],r["low"],r["close"],r["samples"])==(100,103,99,101,4)
    assert r["provisional"] is True
    b.ingest("GOLD",T+timedelta(seconds=7),500,T+timedelta(seconds=11))
    assert b.snapshot(T+timedelta(seconds=11))["GOLD"]["M1"]["high"]==103
    assert not b.snapshot(T+timedelta(seconds=41))
    assert not b.snapshot(T+timedelta(minutes=1))
    t=T+timedelta(minutes=1,seconds=1);b.ingest("GOLD",t,102,t)
    assert b.snapshot(t)["GOLD"]["M1"]["open"]==102

def test_provider_demand_is_bounded(monkeypatch):
    monkeypatch.setattr(live.time,"monotonic",lambda:1000)
    monkeypatch.setattr(live,"DEMAND",{"gold":{},"nasdaq":{}})
    monkeypatch.setattr(live,"LAST",{"gold":{},"nasdaq":{}})
    live.touch("nasdaq","fake")
    assert live.due("nasdaq",1000) is None
    live.touch("nasdaq","M1");live.touch("nasdaq","M15")
    assert live.due("nasdaq",1000)=="M1"
    live.LAST["nasdaq"]["M1"]=1000
    assert live.due("nasdaq",1000)=="M15"
    assert live.due("nasdaq",1101) is None

@pytest.mark.asyncio
async def test_private_assistant_tool_not_available_to_public(monkeypatch):
    native=AsyncMock(return_value={"source":"verified native data"})
    monkeypatch.setattr(chat_service,"native_terminal",native)
    args=json.dumps({"asset":"NQ"})
    assert "unavailable" in await chat_service._tool_result("get_native_terminal",args)
    native.assert_not_awaited()
    assert "verified native data" in await chat_service._tool_result("get_native_terminal",args,private=True)
    native.assert_awaited_once_with("NQ")

@pytest.mark.asyncio
async def test_telegram_authorized_natural_language_and_ask(monkeypatch):
    token="123456:"+"a"*35;chat="1234"
    monkeypatch.setattr(management,"configuration",lambda:(True,token,chat))
    accept=AsyncMock()
    monkeypatch.setattr(assistant,"accept",accept)
    update={"update_id":1,"message":{"chat":{"id":1234,"type":"private"},"from":{"id":1234},"text":"/ask Review Gold"}}
    assert await management.handle_command(update)=={"ok":True}
    accept.assert_awaited_once_with(1,token,chat,"Review Gold",None)
    update["message"]["text"]="Review Nasdaq learning"
    await management.handle_command(update)
    assert accept.await_args.args[3]=="Review Nasdaq learning"
    update["message"]["from"]["id"]=9999
    await management.handle_command(update)
    assert accept.await_count==2

@pytest.mark.asyncio
async def test_duplicate_telegram_update_does_not_spend_model_quota(monkeypatch):
    monkeypatch.setattr(assistant,"claim",lambda key:False)
    answer=AsyncMock()
    monkeypatch.setattr(assistant,"answer",answer)
    await assistant.accept(7,"123456:"+"a"*35,"1234","Market brief")
    answer.assert_not_awaited()

@pytest.mark.asyncio
async def test_telegram_assistant_calls_same_model_and_formats_reply(monkeypatch):
    monkeypatch.setattr(assistant,"HISTORY",[])
    monkeypatch.setattr(assistant,"HITS",__import__("collections").deque())
    monkeypatch.setattr(assistant,"SCOPE",None)
    model=AsyncMock(return_value="Market assessment\n\nNeutral; no verified setup.")
    send=AsyncMock(return_value=("sent",None,12))
    monkeypatch.setattr(chat_service,"get_chat_response",model)
    monkeypatch.setattr(assistant,"telegram_send",send)
    monkeypatch.setattr(assistant,"finish",lambda *a:None)
    await assistant.answer("test","123456:"+"a"*35,"1234","Review Gold")
    assert model.await_args.kwargs["private"] is True
    assert "Research assistant" in send.await_args.args[2]
    assert "Neutral" in send.await_args.args[2]
    assert len(assistant.HISTORY)==2

def test_private_routes_reject_unauthenticated_requests():
    from fastapi.testclient import TestClient
    from app.main import app
    c=TestClient(app)
    assert c.get("/api/marginpad/admin/live-chart").status_code==401
    assert c.get("/api/telegram/admin/assistant-status").status_code==401
    assert c.post("/api/telegram/assistant-connection/refresh").status_code==401
    assert c.post("/api/chat/admin/message",json={"messages":[{"role":"user","content":"test"}]}).status_code==401
