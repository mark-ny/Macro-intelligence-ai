from app.services import telegram_voice as voice
from app.services import chat_service
import httpx

def test_optional_telegram_metadata():
    assert voice.valid_voice({"duration":3,"file_id":"opaque"})
    assert not voice.valid_voice({"duration":3,"file_id":"opaque","file_size":1000001})
    assert not voice.valid_voice({"duration":3,"file_id":"opaque","mime_type":"application/pdf"})

def test_voice_failure_messages_do_not_leak_secrets():
    assert "quota" in voice.failure_message(chat_service.ChatRateLimited())
    assert "API key" in voice.failure_message(chat_service.ChatNotConfigured())
    assert "denied access" in voice.failure_message(voice.VoiceProviderError(401))
    assert "format" in voice.failure_message(voice.VoiceProviderError(422))
    assert "timed out" in voice.failure_message(httpx.ReadTimeout("secret"))
    assert "secret" not in voice.failure_message(RuntimeError("secret"))
