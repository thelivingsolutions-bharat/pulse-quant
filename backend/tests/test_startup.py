import os
import time

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.engine import scanner as scanner_mod
from app.main import app


def _reset_runtime() -> None:
    get_settings.cache_clear()
    scanner_mod._ENGINE = None
    for path in scanner_mod.SNAPSHOT_CACHE_PATHS:
        if path.exists():
            path.unlink()


@pytest.fixture
def live_key_client(monkeypatch):
    monkeypatch.setenv("UPSTOX_API_KEY", "invalid-test-key")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    monkeypatch.setenv("UPSTOX_BASE_URL", "http://127.0.0.1:9")
    _reset_runtime()
    started = time.time()
    with TestClient(app) as client:
        elapsed = time.time() - started
        yield client, elapsed
    _reset_runtime()


def test_startup_with_upstox_key_does_not_block(live_key_client):
    client, elapsed = live_key_client
    assert elapsed < 8.0
    for path in ("/", "/api/health", "/api/snapshot", "/api/plan"):
        response = client.get(path)
        assert response.status_code == 200, path
    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert "invalid-test-key" not in str(health)
    snapshot = client.get("/api/snapshot").json()
    assert "Waiting for Upstox" not in (snapshot.get("data_reason") or "")
    prices = [item["ltp"] for item in snapshot.get("market_strip") or []]
    assert 52665.21 not in prices
    assert 25715.18 not in prices
    assert "invalid-test-key" not in str(snapshot)
    health = client.get("/api/health").json()
    assert health["upstox_configured"] is True
    for _ in range(20):
        if health.get("last_attempt_ist"):
            break
        time.sleep(0.2)
        health = client.get("/api/health").json()
    assert health["last_attempt_ist"]
    assert "Waiting for Upstox" not in (health.get("data_reason") or "")
    assert "invalid-test-key" not in str(health)
