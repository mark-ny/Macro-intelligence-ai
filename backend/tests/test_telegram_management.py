from types import SimpleNamespace
import pytest
from app.services import telegram_management_service as m
def test_webhook_secret_and_private_destination(monkeypatch):
    monkeypatch.setattr(m,"get_settings",lambda:SimpleNamespace(telegram_webhook_secret="a"*40))
    assert m.webhook_allowed("a"*40) and not m.webhook_allowed("a"*39)
    assert m.private_destination("123456789") and not m.private_destination("-10012345") and not m.private_destination("@channel")
@pytest.mark.asyncio
async def test_wrong_chat_command_is_ignored(monkeypatch):
    monkeypatch.setattr(m,"configuration",lambda:(True,"123456:"+"a"*35,"1234"))
    async def forbidden(*args):raise AssertionError("unauthorized chat")
    monkeypatch.setattr(m,"deliver",forbidden)
    assert await m.handle_command({"update_id":1,"message":{"chat":{"id":1235,"type":"private"},"from":{"id":1235},"text":"/signals"}})=={"ok":True}
def test_digest_counts_not_pnl():
    assert "Tracked opportunities: 2" in m.summary([{"status":"completed"},{"status":"invalidated"}])
    assert "no actual broker fills" in m.summary([])
