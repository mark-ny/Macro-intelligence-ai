"""Opt-in voice, fixed hosts and zero-priced model IDs; no local audio persistence."""
import asyncio,base64,re,logging
import httpx
from app.config import get_settings
from app.services import chat_service,telegram_research_state as store
from app.services.signal_lifecycle_service import destination_hash
from app.services.telegram_alert_service import telegram_send

STT="fish-audio/transcribe-2-pro:free"
TTS="fish-audio/s2.1-pro-free:free"
MAX_AUDIO=1000000
API="https://openrouter.ai/api/v1"
logger=logging.getLogger(__name__)

class VoiceProviderError(RuntimeError):
    def __init__(self,status):
        self.status=status
        super().__init__("Voice provider request failed")

def failure_message(exc):
    if isinstance(exc,chat_service.ChatRateLimited):return "Voice request quota reached. Try again later or type your question."
    if isinstance(exc,chat_service.ChatNotConfigured):return "Voice provider API key is not configured on the server."
    if isinstance(exc,VoiceProviderError):
        if exc.status in (401,403):return "Voice provider denied access. Check the server API key and provider permissions."
        if exc.status in (400,422):return "Voice provider rejected the recording format. Try a new short voice note."
        if exc.status==402:return "Voice provider account quota or credit restriction. Text may still be available."
        return "Free transcription provider temporarily unavailable. Try again later or type your question."
    if isinstance(exc,ValueError):return "Voice recording could not be read or transcribed. Send a new Ogg/Opus note up to 45 seconds and 1 MB."
    if isinstance(exc,httpx.TimeoutException):return "Voice transcription timed out. Try a shorter note or type your question."
    return "Voice transcription temporarily unavailable. Try again or type your question."

async def bounded(client,url,maximum,**kwargs):
    async with client.stream("GET",url,**kwargs) as res:
        if res.status_code!=200:raise ValueError("Audio download unavailable")
        out=bytearray()
        async for chunk in res.aiter_bytes():
            out.extend(chunk)
            if len(out)>maximum:raise ValueError("Audio exceeds size limit")
        return bytes(out)

def valid_voice(v):
    return isinstance(v,dict) and type(v.get("duration")) is int and 1<=v["duration"]<=45 and (v.get("file_size") is None or (type(v.get("file_size")) is int and 1<=v["file_size"]<=MAX_AUDIO)) and isinstance(v.get("file_id"),str) and 1<=len(v["file_id"])<=512 and v.get("mime_type") in (None,"audio/ogg","audio/opus")

async def transcribe(token,v,provider="openrouter"):
    if not valid_voice(v):raise ValueError("Send an Ogg/Opus voice note up to 45 seconds and 1 MB.")
    s=get_settings()
    if provider not in ("openrouter","groq"):raise ValueError("Unknown transcription provider")
    if not (s.groq_api_key if provider=="groq" else s.openrouter_api_key).strip():raise chat_service.ChatNotConfigured()
    async with httpx.AsyncClient(timeout=httpx.Timeout(25,connect=5),follow_redirects=False) as client:
        res=await client.post("https://api.telegram.org/bot"+token+"/getFile",json={"file_id":v["file_id"]})
        if res.status_code!=200:raise ValueError("Voice file unavailable")
        data=res.json();path=(data.get("result") or {}).get("file_path")
        if data.get("ok") is not True or not isinstance(path,str) or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+",path) or ".." in path:raise ValueError("Voice file unavailable")
        audio=await bounded(client,"https://api.telegram.org/file/bot"+token+"/"+path,MAX_AUDIO)
        return await transcribe_groq(audio,"ogg") if provider=="groq" else await transcribe_audio(audio,"ogg")

def audio_format(audio,mime):
    if not isinstance(audio,bytes) or not 1<=len(audio)<=MAX_AUDIO:raise ValueError("Invalid audio size")
    if mime=="ogg" and audio.startswith(b"OggS"):return "ogg"
    if mime=="webm" and audio.startswith(b"\x1a\x45\xdf\xa3"):return "webm"
    if mime=="wav" and audio[:4]==b"RIFF" and audio[8:12]==b"WAVE":return "wav"
    raise ValueError("Invalid audio format")

async def transcribe_audio(audio,mime):
    fmt=audio_format(audio,mime)
    s=get_settings()
    if not s.openrouter_api_key.strip() or s.openrouter_api_key.strip()=="REPLACE_ME":raise chat_service.ChatNotConfigured()
    await asyncio.to_thread(chat_service._reserve_request,s)
    async with httpx.AsyncClient(timeout=httpx.Timeout(35,connect=5),follow_redirects=False) as client:
        res=await client.post(API+"/audio/transcriptions",headers={"Authorization":"Bearer "+s.openrouter_api_key},json={"model":STT,"input_audio":{"data":base64.b64encode(audio).decode("ascii"),"format":fmt},"response_format":"json"})
        if res.status_code==429:raise chat_service.ChatRateLimited()
        if res.status_code!=200:raise VoiceProviderError(res.status_code)
        text=res.json().get("text")
        if not isinstance(text,str) or not 1<=len(text.strip())<=2000:raise ValueError("No usable transcript")
        return text.strip()

async def transcribe_groq(audio,mime):
    """Explicitly opted-in Telegram provider; bounded uploads, no persistence."""
    fmt=audio_format(audio,mime)
    s=get_settings();key=s.groq_api_key.strip()
    if not key or key=="REPLACE_ME":raise chat_service.ChatNotConfigured()
    await asyncio.to_thread(chat_service._reserve_request,s)
    mime_type={"ogg":"audio/ogg","webm":"audio/webm","wav":"audio/wav"}[fmt]
    async with httpx.AsyncClient(timeout=httpx.Timeout(35,connect=5),follow_redirects=False) as client:
        res=await client.post("https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization":"Bearer "+key},
            files={"file":("voice."+fmt,audio,mime_type)},
            data={"model":"whisper-large-v3-turbo","response_format":"json"})
        if res.status_code==429:raise chat_service.ChatRateLimited()
        if res.status_code!=200:raise VoiceProviderError(res.status_code)
        text=res.json().get("text")
        if not isinstance(text,str) or not 1<=len(text.strip())<=2000:raise ValueError("No usable transcript")
        return text.strip()

async def synthesize(text):
    s=get_settings();voice=s.telegram_tts_voice.strip()
    if not voice or len(voice)>128 or not s.openrouter_api_key.strip() or s.openrouter_api_key.strip()=="REPLACE_ME":raise chat_service.ChatNotConfigured()
    if not isinstance(text,str) or not 1<=len(text.strip())<=1000:raise ValueError("Invalid speech text")
    await asyncio.to_thread(chat_service._reserve_request,s)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30,connect=5),follow_redirects=False) as client:
        async with client.stream("POST",API+"/audio/speech",headers={"Authorization":"Bearer "+s.openrouter_api_key},json={"model":TTS,"voice":voice,"input":text,"response_format":"mp3"}) as res:
            if res.status_code==429:raise chat_service.ChatRateLimited()
            if res.status_code!=200:raise RuntimeError("Free speech provider unavailable")
            data=bytearray()
            async for chunk in res.aiter_bytes():
                data.extend(chunk)
                if len(data)>MAX_AUDIO:raise RuntimeError("Speech exceeds output limit")
        if not data or not (data[:3]==b"ID3" or len(data)>2 and data[0]==255 and data[1]&224==224):raise RuntimeError("Invalid speech audio")
        return bytes(data)

async def speak(token,chat,text):
    try:audio=await synthesize(text[:1000])
    except Exception:return False
    async with httpx.AsyncClient(timeout=httpx.Timeout(30,connect=5),follow_redirects=False) as client:
        res=await client.post("https://api.telegram.org/bot"+token+"/sendVoice",data={"chat_id":chat,"caption":"AI-generated spoken summary; full text above."},files={"voice":("research.mp3",audio,"audio/mpeg")})
        return res.status_code==200 and res.json().get("ok") is True

async def accept(uid,token,chat,voice,background):
    from app.services import telegram_assistant_service as assistant
    scope=destination_hash(token,chat);key="voice:"+scope[:16]+":"+str(uid)
    if not await asyncio.to_thread(assistant.claim,key):return
    async def run():
        try:
            _,state=await asyncio.to_thread(store.load,scope)
            if not state.get("voice") or not get_settings().telegram_voice_enabled:
                body="Use /voice on to consent to voice transcription." if not state.get("voice") else "Voice consent saved, but the server voice feature is disabled. Enable TELEGRAM_VOICE_ENABLED on Render."
                status,error,mid=await telegram_send(token,chat,body)
                await asyncio.to_thread(assistant.finish,key,status,error,mid);return
            provider=state.get("voice_provider","openrouter")
            text=await transcribe(token,voice,provider)
        except Exception as exc:
            logger.warning("Telegram voice failure: type=%s provider_status=%s",type(exc).__name__,exc.status if isinstance(exc,VoiceProviderError) else None)
            body=failure_message(exc)
            if isinstance(exc,VoiceProviderError) and exc.status==402 and locals().get("provider")=="openrouter":
                body+=" Check OpenRouter credits, or use /voice groq after configuring GROQ_API_KEY."
            status,error,mid=await telegram_send(token,chat,body)
            await asyncio.to_thread(assistant.finish,key,status,error,mid);return
        # Transcripts are questions only, never interpreted as mutation commands.
        await assistant.answer(key,token,chat,"Voice transcript (may contain recognition errors): "+text,spoken=True)
    if background is not None:background.add_task(run)
    else:await run()
