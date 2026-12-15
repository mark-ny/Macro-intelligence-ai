import asyncio
from types import SimpleNamespace
from app.services import telegram_voice as voice,groq_voice_quota as quota
from app.services import telegram_research_commands as commands

def test_groq_transcription_uses_fixed_endpoint(monkeypatch):
    seen={}
    class Client:
        def __init__(self,**kwargs):assert kwargs["follow_redirects"] is False
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def post(self,url,**kwargs):
            seen.update(url=url,**kwargs)
            return SimpleNamespace(status_code=200,json=lambda:{"text":" Gold update "})
    monkeypatch.setattr(voice,"get_settings",lambda:SimpleNamespace(groq_api_key="fixture"))
    reservations=[]
    monkeypatch.setattr(quota,"reserve",lambda k,n:reservations.append((k,n)))
    monkeypatch.setattr(voice.chat_service,"_reserve_request",lambda s:(_ for _ in ()).throw(AssertionError("OpenRouter quota consumed")))
    monkeypatch.setattr(voice.httpx,"AsyncClient",Client)
    assert asyncio.run(voice.transcribe_groq(b"OggSfixture","ogg",duration=15))=="Gold update"
    assert reservations==[("stt",15)]
    assert seen["url"]=="https://api.groq.com/openai/v1/audio/transcriptions"
    assert seen["data"]["model"]=="whisper-large-v3-turbo"
    assert seen["files"]["file"][2]=="audio/ogg"

def test_voice_provider_consent_is_explicit(monkeypatch):
    state={}
    monkeypatch.setattr(commands.store,"change",lambda scope,fn:fn(state))
    asyncio.run(commands.run("/voice groq",1,"token","1"))
    assert state=={"voice":True,"voice_provider":"groq"}
    asyncio.run(commands.run("/voice on",2,"token","1"))
    assert state=={"voice":True,"voice_provider":"openrouter"}
    asyncio.run(commands.run("/voice off",3,"token","1"))
    assert state["voice"] is False
