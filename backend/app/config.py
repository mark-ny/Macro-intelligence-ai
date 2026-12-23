"""Central settings. Loaded once and cached so every module shares one instance."""
import json
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    cors_origins: list[str] = ["http://localhost:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value):
        """Render env vars are plain strings. Accept either a JSON array
        ('["https://a.com","https://b.com"]') or a plain comma-separated
        list ('https://a.com,https://b.com') so a misformatted env var
        can't crash startup — it used to require strict JSON and raise a
        pydantic ValidationError before the app ever got a chance to run."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value

    # Supabase
    supabase_url: str = ""
    supabase_service_key: str = ""

    # Data providers (free tiers — see README for signup links)
    fred_api_key: str = ""
    twelvedata_api_key: str = ""
    currents_api_key: str = ""

    # OpenRouter assistant. Never place this key in NEXT_PUBLIC_* variables.
    openrouter_api_key: str = ""
    openrouter_model: str = "nvidia/nemotron-3.5-super-vl:free"
    openrouter_requests_per_day: int = 45
    openrouter_requests_per_minute: int = 15

    # Server-only Telegram credentials. Disabled until explicitly enabled.
    telegram_alerts_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_reports_enabled: bool = False
    telegram_personal_research_enabled: bool = False
    telegram_voice_enabled: bool = False
    telegram_autonomous_research_enabled: bool = False
    telegram_tts_voice: str = ""
    groq_api_key: str = ""
    nasdaq_validated_alerts_enabled: bool = False
    telegram_webhook_secret: str = ""
    marginpad_enabled: bool = False
    marginpad_validated_alerts_enabled: bool = False
    marginpad_autonomous_policy_enabled: bool = False
    marginpad_api_key: str = ""
    marginpad_nasdaq_symbol: str = ""
    marginpad_history_enabled: bool = True
    marginpad_session_calendar_json: str = ""
    marginpad_derivatives_enabled: bool = True
    marginpad_requests_per_minute: int = 12
    tickerall_enabled: bool = False
    tickerall_api_key: str = ""
    # Empty selects the historical paper-only mode. A mismatch disables all entries.
    tickerall_demo_dataset: str = ""
    tickerall_account_id: str = ""
    tickerall_auto_reconnect_enabled: bool = False
    tickerall_durable_recovery_enabled: bool = False
    tickerall_demo_investor_password: str = ""
    tickerall_demo_login: str = ""
    tickerall_demo_server: str = ""
    tickerall_gold_symbol: str = ""
    tickerall_nasdaq_symbol: str = ""
    tickerall_nasdaq_research_enabled: bool = False
    tickerall_session_calendar_json: str = ""
    tickerall_history_enabled: bool = False
    tickerall_stream_enabled: bool = False
    tickerall_live_research_enabled: bool = False
    tickerall_broker_alerts_enabled: bool = False
    tickerall_auto_policy_rollback_enabled: bool = False
    fast_scan_enabled: bool = False
    fast_scan_5m_enabled: bool = False

    # Shared secret checked on POST /*/refresh so GitHub Actions (and only
    # GitHub Actions) can trigger background refreshes. Also doubles as the
    # keep-warm ping that stops Render's free web service from sleeping and
    # Supabase's free project from pausing after 7 idle days.
    refresh_token: str = ""

    enable_internal_scheduler: bool = False
    cache_ttl_seconds: int = 900  # 15 minutes


@lru_cache
def get_settings() -> Settings:
    return Settings()
