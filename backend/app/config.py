from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    demo_mode: bool = True
    # When no Upstox token is configured the scanner stays on demo data.
    scan_interval_seconds: int = 20
    signal_score_threshold: float = 72.0
    log_level: str = "INFO"

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    upstox_api_key: str = ""
    upstox_api_secret: str = ""
    upstox_access_token: str = ""
    upstox_redirect_uri: str = "http://localhost:8000/api/upstox/callback"
    upstox_base_url: str = "https://api.upstox.com"

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_anon_key: str = ""

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_signal_cooldown_seconds: int = 900
    telegram_event_cooldown_seconds: int = 1800
    telegram_min_score: float = 75.0
    telegram_plan_cooldown_seconds: int = 3600

    fii_dii_url: str = ""
    bulk_deals_url: str = ""

    @property
    def cors_origin_list(self) -> List[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def upstox_configured(self) -> bool:
        return bool(self.upstox_access_token.strip())

    @property
    def supabase_configured(self) -> bool:
        key = self.supabase_service_role_key or self.supabase_anon_key
        return bool(self.supabase_url.strip() and key.strip())

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())

    @property
    def use_live_market_data(self) -> bool:
        return self.upstox_configured and not self.demo_mode


@lru_cache
def get_settings() -> Settings:
    return Settings()
