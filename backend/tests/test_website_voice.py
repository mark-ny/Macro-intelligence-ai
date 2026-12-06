from types import SimpleNamespace
from unittest.mock import AsyncMock
import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from app.main import app
from app.deps import verify_admin
from app.config import Settings
from app.services import telegram_voice as voice,chat_service as chat

def test_audio_signatures():
    assert voice.audio_format(b"OggSfixture","ogg")=="ogg"
    assert voice.audio_format(b"\x1a\x45\xdf\xa3fixture","webm")=="webm"
    assert voice.audio_format(b"RIFF\x00\x00\x00\x00WAVEfixture","wav")=="wav"
    for data,fmt in ((b"bad","ogg"),(b"OggS","webm"),(b"OggS","mp3"),(b"","ogg"),(b"OggS"+b"x"*1000000,"ogg")):
        with pytest.raises(ValueError):voice.audio_format(data,fmt)

def test_voice_requires_admin_and_checks_bounds(monkeypatch):
    client=TestClient(app)
    mock=AsyncMock(return_value="Test question")
    monkeypatch.setattr(voice,"transcribe_audio",mock)
    assert client.post("/api/chat/admin/voice/transcribe",content=b"OggS",headers={"Content-Type":"audio/ogg"}).status_code==401
    assert client.post("/api/chat/admin/voice/speak",json={"text":"test"}).status_code==401
    app.dependency_overrides[verify_admin]=lambda:"fixture-admin"
    from app.routers import chat as routes
    monkeypatch.setattr(routes,"_check_rate_limit",lambda _:None)
    try:
        assert client.post("/api/chat/admin/voice/transcribe",content=b"OggS",headers={"Content-Type":"application/json"}).status_code==415
        assert client.post("/api/chat/admin/voice/transcribe",content=b"OggS"+b"x"*240000,headers={"Content-Type":"audio/ogg"}).status_code==413
        res=client.post("/api/chat/admin/voice/transcribe",content=b"OggSfixture",headers={"Content-Type":"audio/ogg;codecs=opus"})
        assert res.status_code==200 and res.json()=={"text":"Test question"}
        assert res.headers["cache-control"]=="no-store"
        mock.assert_awaited_once_with(b"OggSfixture","ogg")
        monkeypatch.setattr(voice,"synthesize",AsyncMock(return_value=b"ID3fixture"))
        res=client.post("/api/chat/admin/voice/speak",json={"text":"Test"})
        assert res.status_code==200 and res.content==b"ID3fixture" and res.headers["content-type"]=="audio/mpeg"
        assert client.post("/api/chat/admin/voice/speak",json={"text":"x"*1001}).status_code==422
    finally:app.dependency_overrides.pop(verify_admin,None)

@pytest.mark.asyncio
@respx.mock
async def test_shared_free_audio_reservations(monkeypatch):
    settings=Settings(openrouter_api_key="fixture",telegram_tts_voice="fixture-voice")
    monkeypatch.setattr(voice,"get_settings",lambda:settings)
    reserved=[]
    monkeypatch.setattr(chat,"_reserve_request",lambda s:reserved.append(s))
    transcription=respx.post(voice.API+"/audio/transcriptions").mock(return_value=httpx.Response(200,json={"text":"What is Gold?"}))
    speech=respx.post(voice.API+"/audio/speech").mock(return_value=httpx.Response(200,content=b"ID3fixture"))
    assert await voice.transcribe_audio(b"OggSfixture","ogg")=="What is Gold?"
    assert await voice.synthesize("An answer")==b"ID3fixture"
    import json
    stt=json.loads(transcription.calls[0].request.content)
    tts=json.loads(speech.calls[0].request.content)
    assert stt["model"]==voice.STT and stt["input_audio"]["format"]=="ogg"
    assert tts["model"]==voice.TTS and tts["voice"]=="fixture-voice"
    assert len(reserved)==2
    with pytest.raises(ValueError):await voice.transcribe_audio(b"bad","ogg")
    assert len(reserved)==2
