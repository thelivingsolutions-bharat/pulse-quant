import time

from fastapi.testclient import TestClient

from app.config import get_settings
from app.engine import scanner as scanner_mod
from app.main import app


def test_cached_snapshot_and_plan_return_quickly():
    get_settings.cache_clear()
    scanner_mod._ENGINE = None
    with TestClient(app) as client:
        client.get("/api/snapshot")
        timings = []
        responses = []
        for path in ("/api/snapshot", "/api/plan", "/api/notifications"):
            started = time.perf_counter()
            responses.append(client.get(path))
            timings.append((time.perf_counter() - started) * 1000)
    assert all(response.status_code == 200 for response in responses)
    assert all(elapsed_ms < 50 for elapsed_ms in timings), timings
    scanner_mod._ENGINE = None
    get_settings.cache_clear()
