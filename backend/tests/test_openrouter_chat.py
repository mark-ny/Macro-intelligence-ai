import httpx
import pytest
import respx

from app.config import Settings
from app.services import chat_service as chat


@pytest.fixture(autouse=True)
def config(monkeypatch):
    settings = Settings(openrouter_api_key="test-key", openrouter_model="nvidia/nemotron-3.5-super-vl:free")
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    from types import SimpleNamespace
    requests = []
    class FakeDatabase:
        def rpc(self, name, params):
            assert name == "reserve_openrouter_request"
            def execute():
                allowed = len(requests) < min(params["p_daily"], params["p_minute"])
                if allowed:
                    requests.append(1)
                return SimpleNamespace(data=allowed)
            return SimpleNamespace(execute=execute)
    monkeypatch.setattr(chat, "get_supabase", lambda: FakeDatabase())
    yield settings


@pytest.mark.asyncio
@respx.mock
async def test_openrouter_reply():
    route = respx.post(chat.OPENROUTER_URL).mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "Answer"}}]})
    )
    assert await chat.get_chat_response([{"role": "user", "content": "Hello"}]) == "Answer"
    assert route.called
    import json
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert route.calls.last.request.headers["Authorization"] == "Bearer test-key"
    assert body["tools"][0]["type"] == "function"


@pytest.mark.asyncio
@respx.mock
async def test_tool_round(monkeypatch):
    async def fake_tool(name, args):
        assert name == "get_market_snapshot"
        return {"asset": args["asset"]}
    monkeypatch.setattr(chat, "_run_tool", fake_tool)
    route = respx.post(chat.OPENROUTER_URL)
    route.side_effect = [
        httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [{"id": "call1", "type": "function", "function": {"name": "get_market_snapshot", "arguments": "{\"asset\":\"XAUUSD\"}"}}]}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "Gold snapshot"}}]}),
    ]
    assert await chat.get_chat_response([{"role": "user", "content": "Gold?"}]) == "Gold snapshot"
    assert route.call_count == 2
    import json
    assert json.loads(route.calls.last.request.content)["messages"][-1]["tool_call_id"] == "call1"


@pytest.mark.asyncio
async def test_missing_key(config):
    config.openrouter_api_key = ""
    with pytest.raises(chat.ChatNotConfigured):
        await chat.get_chat_response([])


@pytest.mark.asyncio
async def test_paid_model_rejected(config):
    config.openrouter_model = "nvidia/nemotron-3.5-super-vl"
    with pytest.raises(chat.ChatNotConfigured):
        await chat.get_chat_response([])


@pytest.mark.asyncio
@respx.mock
async def test_provider_429():
    respx.post(chat.OPENROUTER_URL).mock(return_value=httpx.Response(429))
    with pytest.raises(chat.ChatRateLimited):
        await chat.get_chat_response([])


def test_local_budget(config):
    config.openrouter_requests_per_day = 1
    chat._reserve_request(config)
    with pytest.raises(chat.ChatRateLimited):
        chat._reserve_request(config)
