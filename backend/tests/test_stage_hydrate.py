import asyncio

import pytest

from app.config import Settings
from app.engine.scanner import ScanEngine
from app.models import DataStatus, Quote
from app.providers.upstox import UpstoxMarketDataProvider
from app.universe import NIFTY_50


def _quote(symbol: str, ltp: float, change_pct: float = 0.4) -> Quote:
    return Quote(
        symbol=symbol,
        name=symbol,
        ltp=ltp,
        open=ltp,
        high=ltp * 1.01,
        low=ltp * 0.99,
        close=ltp,
        prev_close=ltp / (1 + change_pct / 100),
        change=ltp * change_pct / 100,
        change_pct=change_pct,
    )


@pytest.mark.asyncio
async def test_stage1_quotes_populate_desk_when_enrichment_times_out(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    engine = ScanEngine(settings=settings, provider=provider)
    prices = {
        "NIFTY": 25728.55,
        "SENSEX": 83654.40,
        "BANKNIFTY": 63909.60,
        "INDIAVIX": 13.39,
        "CRUDEOIL": 7529.00,
    }

    async def fake_quotes(symbols):
        rows = {}
        for symbol in symbols:
            ltp = prices.get(symbol, 1000.0 + (sum(ord(ch) for ch in symbol) % 400))
            provider.real_quotes.add(symbol)
            rows[symbol] = _quote(symbol, ltp, 0.6 if symbol != "INDIAVIX" else -5.44)
        return rows

    async def slow_scan():
        await asyncio.sleep(5)
        raise asyncio.TimeoutError()

    monkeypatch.setattr(provider, "get_quotes", fake_quotes)
    monkeypatch.setattr(engine, "scan_once", slow_scan)
    monkeypatch.setattr("app.engine.scanner.SCAN_BUDGET_SECONDS", 0.05)
    monkeypatch.setattr("app.engine.scanner.is_cash_market_open", lambda now=None: False)

    snapshot = await engine._bounded_scan()
    strip = {item.symbol: item.ltp for item in snapshot.market_strip}
    assert strip["NIFTY"] == 25728.55
    assert strip["BANKNIFTY"] == 63909.60
    assert strip["CRUDEOIL"] == 7529.00
    assert snapshot.breadth.advances + snapshot.breadth.declines > 0
    assert snapshot.trading_plan is not None
    assert len(snapshot.trading_plan.conviction_book) >= 15
    assert snapshot.data_status == DataStatus.EOD
    assert "enrichment" in snapshot.data_reason
    await provider.close()


@pytest.mark.asyncio
async def test_candle_timeout_does_not_blank_stage1_quotes(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    engine = ScanEngine(settings=settings, provider=provider)

    async def fake_quotes(symbols):
        rows = {}
        for symbol in symbols:
            ltp = 25728.55 if symbol == "NIFTY" else 63909.60 if symbol == "BANKNIFTY" else 1200.0
            provider.real_quotes.add(symbol)
            rows[symbol] = _quote(symbol, ltp)
        return rows

    async def boom(*_args, **_kwargs):
        raise TimeoutError("candle timeout")

    monkeypatch.setattr(provider, "get_quotes", fake_quotes)
    monkeypatch.setattr(provider, "get_candles", boom)
    monkeypatch.setattr(provider, "get_option_chain", boom)
    monkeypatch.setattr(provider, "get_previous_day", boom)
    monkeypatch.setattr("app.engine.scanner.is_cash_market_open", lambda now=None: False)

    await engine.publish_fast_quotes()
    assert engine.latest is not None
    assert engine.latest.market_strip
    assert engine.latest.breadth.constituents
    before = engine.latest.market_strip[0].ltp
    snapshot = await engine._bounded_scan()
    assert snapshot.market_strip
    assert snapshot.market_strip[0].ltp == before or snapshot.market_strip[0].ltp == 25728.55
    assert snapshot.breadth.advances + snapshot.breadth.declines + snapshot.breadth.unchanged > 0
    assert snapshot.trading_plan is not None
    await provider.close()
