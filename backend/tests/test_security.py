from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.engine import scanner as scanner_mod
from app.ratelimit import reset_rate_limits


def test_cors_drops_wildcard_origins():
    settings = Settings(cors_origins="*, https://pulse-quant.apps.grok.bot, ")
    assert settings.cors_origin_list == ["https://pulse-quant.apps.grok.bot"]


def test_docs_hidden_when_published(monkeypatch):
    monkeypatch.setenv("CURSOR_APP_ID", "app_test")
    monkeypatch.setenv("NODE_ENV", "production")
    get_settings.cache_clear()
    scanner_mod._ENGINE = None
    import importlib
    import app.main as main_mod

    importlib.reload(main_mod)
    with TestClient(main_mod.app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        denied = client.post("/api/scan")
        assert denied.status_code == 401
    monkeypatch.delenv("CURSOR_APP_ID", raising=False)
    monkeypatch.delenv("NODE_ENV", raising=False)
    importlib.reload(main_mod)
    scanner_mod._ENGINE = None


def test_expensive_scan_is_rate_limited(monkeypatch):
    reset_rate_limits()
    monkeypatch.setenv("UPSTOX_API_KEY", "")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    get_settings.cache_clear()
    scanner_mod._ENGINE = None
    from app.main import app

    with TestClient(app) as client:
        statuses = [client.post("/api/scan").status_code for _ in range(7)]
    assert statuses[:6] == [200, 200, 200, 200, 200, 200]
    assert statuses[6] == 429
    reset_rate_limits()
    scanner_mod._ENGINE = None
    get_settings.cache_clear()
