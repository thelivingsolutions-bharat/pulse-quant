import httpx
import pytest

from app.config import Settings
from app.engine.scanner import FETCHING_UPSTOX, ScanEngine
from app.models import Quote
from app.providers.upstox import UpstoxMarketDataProvider
from app.universe import NIFTY_50, NIFTY_INSTRUMENT_KEYS


def _quote(symbol: str, ltp: float) -> Quote:
    return Quote(
        symbol=symbol,
        name=symbol,
        ltp=ltp,
        open=ltp,
        high=ltp,
        low=ltp,
        close=ltp,
        prev_close=ltp,
        change=0.4,
        change_pct=0.4,
    )


@pytest.mark.asyncio
async def test_failed_quotes_replace_fetching_reason(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    engine = ScanEngine(settings=settings, provider=provider)
    engine.latest = engine.loading_snapshot()
    assert engine.latest.data_reason == FETCHING_UPSTOX

    async def unauthorized(_symbols):
        provider.status_reason = "Upstox HTTP 401 (UDAPI100050): Invalid token used to access API"
        raise PermissionError(provider.status_reason)

    monkeypatch.setattr(provider, "get_quotes", unauthorized)
    snapshot = await engine._bounded_scan()
    assert snapshot.data_reason != FETCHING_UPSTOX
    assert "401" in snapshot.data_reason
    assert snapshot.regime_detail == snapshot.data_reason

    engine.latest = engine.loading_snapshot()

    async def timed_out(_symbols):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(provider, "get_quotes", timed_out)
    snapshot = await engine._bounded_scan()
    assert snapshot.data_reason == "Upstox quotes timeout (retrying…)"
    assert snapshot.regime_detail == snapshot.data_reason
    if engine._retry_task:
        engine._retry_task.cancel()
    await provider.close()


@pytest.mark.asyncio
async def test_stage1_publishes_without_instrument_master_or_crude(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    engine = ScanEngine(settings=settings, provider=provider)
    seen = {"master": 0}

    async def no_master(*_args, **_kwargs):
        seen["master"] += 1
        return None

    async def fake_get(path, params=None):
        assert "complete.json" not in path
        keys = (params or {}).get("instrument_key", "")
        rows = {}
        for symbol, key in {**provider._instrument_cache}.items():
            if key in keys.split(","):
                token = key.replace("|", ":")
                rows[token] = {
                    "instrument_token": key,
                    "last_price": 25728.55 if symbol == "NIFTY" else 63909.6 if symbol == "BANKNIFTY" else 1000.0,
                    "net_change": 1.0,
                    "ohlc": {"open": 1000, "high": 1010, "low": 990, "close": 999},
                }
        return rows

    monkeypatch.setattr(provider, "_load_crude_contract", no_master)
    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr("app.engine.scanner.is_cash_market_open", lambda now=None: False)
    quotes = await engine.publish_fast_quotes()
    assert "CRUDEOIL" not in quotes
    strip = {item.symbol for item in engine.latest.market_strip}
    assert {"NIFTY", "SENSEX", "BANKNIFTY", "INDIAVIX"} <= strip
    assert "CRUDEOIL" not in strip
    assert engine.latest.breadth.advances + engine.latest.breadth.declines + engine.latest.breadth.unchanged == len(NIFTY_50)
    assert all(symbol in NIFTY_INSTRUMENT_KEYS for symbol in NIFTY_50)
    assert engine.latest.trading_plan is not None
    await provider.close()


@pytest.mark.asyncio
async def test_transient_timeout_does_not_lock_circuit(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    calls = {"n": 0}

    async def flaky_get(path, params=None):
        calls["n"] += 1
        if calls["n"] == 1:
            provider.mark_fallback("Upstox quotes timeout")
            raise httpx.TimeoutException("timed out")
        return {
            "NSE_INDEX:Nifty 50": {
                "instrument_token": "NSE_INDEX|Nifty 50",
                "last_price": 25728.55,
                "net_change": 68.3,
                "ohlc": {"open": 25709.6, "high": 25819.6, "low": 25543.3, "close": 25660.25},
            }
        }

    monkeypatch.setattr(provider, "_get", flaky_get)
    with pytest.raises(httpx.TimeoutException):
        await provider.get_quotes(["NIFTY"])
    assert provider._circuit_open is False
    quotes = await provider.get_quotes(["NIFTY"])
    assert quotes["NIFTY"].ltp == 25728.55
    assert provider._circuit_open is False
    await provider.close()
