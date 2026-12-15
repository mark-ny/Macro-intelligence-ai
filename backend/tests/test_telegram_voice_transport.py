import asyncio
import httpx
import pytest
from app.services import telegram_voice as voice

def test_retrieval_retries_then_succeeds(monkeypatch):
    attempts=[]
    async def operation():
        attempts.append(1)
        if len(attempts)<3:raise httpx.ConnectTimeout("secret")
        return b"OggSfixture"
    async def no_sleep(seconds):pass
    monkeypatch.setattr(voice.asyncio,"sleep",no_sleep)
    assert asyncio.run(voice.retry_telegram("telegram_audio_download",operation))==b"OggSfixture"
    assert len(attempts)==3

def test_retrieval_failure_reports_stage_not_secret(monkeypatch):
    attempts=[]
    async def operation():
        attempts.append(1)
        raise httpx.ConnectTimeout("secret")
    async def no_sleep(seconds):pass
    monkeypatch.setattr(voice.asyncio,"sleep",no_sleep)
    with pytest.raises(voice.VoiceTransportError) as err:
        asyncio.run(voice.retry_telegram("telegram_file_lookup",operation))
    assert len(attempts)==3
    assert err.value.stage=="telegram_file_lookup"
    assert "secret" not in str(err.value)
    assert "quota was not used" in voice.failure_message(err.value)

def test_invalid_file_is_not_retried():
    attempts=[]
    async def operation():
        attempts.append(1)
        raise ValueError("bad file")
    with pytest.raises(ValueError):
        asyncio.run(voice.retry_telegram("telegram_file_lookup",operation))
    assert len(attempts)==1
