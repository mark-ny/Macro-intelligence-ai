import asyncio
import pytest
from app.services import telegram_voice as voice,groq_voice_quota as quota
from app.services import telegram_research_commands as commands,chat_service

def test_provider_specific_recording_limits():
    v={"duration":180,"file_size":5000000,"file_id":"opaque","mime_type":"audio/ogg"}
    assert voice.valid_voice(v,"groq")
    assert not voice.valid_voice(v,"openrouter")
    assert not voice.valid_voice({**v,"duration":181},"groq")
    assert not voice.valid_voice({**v,"file_size":5000001},"groq")

def test_rolling_quota_and_independent_usage(monkeypatch):
    state={}
    monkeypatch.setattr(quota.store,"change",lambda scope,fn:fn(state))
    monkeypatch.setattr(quota.store,"load",lambda scope:(0,state))
    for _ in range(10):quota.reserve("stt",180)
    with pytest.raises(chat_service.ChatRateLimited):quota.reserve("stt",10)
    quota.reserve("tts",200)
    report=quota.report()
    assert report["stt"]["remaining_units_hour"]==0
    assert report["stt"]["remaining_day"]==90
    assert report["tts"]["remaining_day"]==29
    assert report["tts"]["remaining_units_day"]==5800
    _,remaining=quota.snapshot([[100,10],[200,10]],"stt",86501)
    assert remaining["remaining_day"]==99

def test_speech_requires_separate_opt_in(monkeypatch):
    state={}
    monkeypatch.setattr(commands.store,"change",lambda scope,fn:fn(state))
    asyncio.run(commands.run("/voice groq",1,"token","1"))
    assert "speech_provider" not in state
    asyncio.run(commands.run("/voice speech groq",2,"token","1"))
    assert state["speech_provider"]=="groq"
    asyncio.run(commands.run("/voice speaker daniel",3,"token","1"))
    assert state["groq_voice"]=="daniel"
    asyncio.run(commands.run("/voice speech off",4,"token","1"))
    assert state["speech_provider"]=="off"
