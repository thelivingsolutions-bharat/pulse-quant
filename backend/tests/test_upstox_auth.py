import httpx
import pytest

from app.config import Settings
from app.engine.scanner import ScanEngine
from app.providers.upstox import UpstoxMarketDataProvider, safe_upstox_reason


def test_api_key_alone_activates_live_mode():
    settings = Settings(demo_mode=True, upstox_api_key="analytics-key", upstox_api_secret="", upstox_access_token="")
    assert settings.upstox_configured is True
    assert settings.upstox_credential == "analytics-key"
    assert settings.use_live_market_data is True


def test_access_token_still_preferred_when_present():
    settings = Settings(upstox_api_key="analytics-key", upstox_access_token="oauth-token")
    assert settings.upstox_credential == "oauth-token"


def test_blank_keys_stay_in_demo_mode():
    settings = Settings(demo_mode=True, upstox_api_key="", upstox_access_token="")
    assert settings.upstox_configured is False
    assert settings.use_live_market_data is False
    engine = ScanEngine(settings=settings)
    assert engine.provider.status == "demo"


def test_upstox_client_uses_api_key_as_bearer():
    settings = Settings(upstox_api_key="single-key-token", upstox_access_token="")
    provider = UpstoxMarketDataProvider(settings)
    assert provider._client.headers["Authorization"] == "Bearer single-key-token"
    assert "single-key-token" not in provider.status_reason


def test_safe_reason_never_includes_secret_or_traceback():
    reason = safe_upstox_reason(PermissionError("Bearer super-secret-key exploded"), secret="super-secret-key")
    assert reason == "Upstox HTTP 401: Invalid token"
    assert "super-secret-key" not in reason
    assert "Traceback" not in reason
    timeout = safe_upstox_reason(httpx.TimeoutException("timed out"))
    assert timeout == "Upstox timeout"


def test_http_error_reason_includes_status_and_upstox_code():
    response = httpx.Response(
        401,
        json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Invalid token used to access API"}]},
        request=httpx.Request("GET", "https://api.upstox.com/v2/market-quote/ltp"),
    )
    reason = safe_upstox_reason(response=response, secret="super-secret-key")
    assert reason == "Upstox HTTP 401 (UDAPI100050): Invalid token used to access API"
    assert "super-secret-key" not in reason


@pytest.mark.asyncio
async def test_failed_live_quote_falls_back_with_safe_reason(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)

    async def boom(*_args, **_kwargs):
        raise PermissionError("Upstox rejected the API key")

    monkeypatch.setattr(provider, "_get", boom)
    monkeypatch.setattr("app.providers.upstox.is_cash_market_open", lambda now=None: True)
    with pytest.raises(PermissionError):
        await provider.get_quote("NIFTY")
    assert provider.status == "demo"
    assert provider.status_reason == "Upstox HTTP 401: Invalid token"
    assert "single-key-token" not in provider.status_reason
    await provider.close()
