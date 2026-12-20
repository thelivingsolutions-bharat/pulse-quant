from datetime import datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.engine.scanner import ScanEngine
from app.models import Candle, DataStatus
from app.providers.demo import DemoMarketDataProvider
from app.providers.upstox import UpstoxMarketDataProvider

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.mark.asyncio
async def test_mocked_eod_scan_uses_real_strip_prices(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token", scan_interval_seconds=20)
    demo = DemoMarketDataProvider()
    provider = UpstoxMarketDataProvider(settings, fallback=demo)
    engine = ScanEngine(settings=settings, provider=provider)
    friday = datetime(2026, 12, 18, 15, 30, tzinfo=IST)
    closes = {
        "NIFTY": 25728.55,
        "SENSEX": 83654.40,
        "BANKNIFTY": 63909.60,
        "INDIAVIX": 13.39,
        "CRUDEOIL": 5412.00,
    }

    async def fake_prepare():
        provider._auth_ok = True
        provider._circuit_open = False
        provider._prepared = True
        provider.mark_live()

    async def fake_candles(symbol, timeframe, limit=120):
        close = closes.get(symbol, 1000.0 + (sum(ord(ch) for ch in symbol) % 200))
        provider.mark_live()
        provider._candle_ok[(symbol, timeframe)] = True
        rows = []
        for idx in range(max(limit, 30)):
            price = close - (max(limit, 30) - idx) * 0.4
            rows.append(
                Candle(
                    ts=friday - timedelta(minutes=15 * (max(limit, 30) - idx)),
                    open=price,
                    high=price + 8,
                    low=price - 8,
                    close=price if idx < max(limit, 30) - 1 else close,
                    volume=1000,
                )
            )
        rows[-1].close = close
        return rows[-limit:]

    async def fake_chain(underlying):
        return await demo.get_option_chain(underlying)

    async def fake_quote(symbol):
        from app.models import Quote
        close = closes.get(symbol, 1000.0 + (sum(ord(ch) for ch in symbol) % 200))
        provider.mark_live()
        provider.real_quotes.add(symbol)
        return Quote(
            symbol=symbol,
            name=symbol,
            ltp=close,
            open=close,
            high=close,
            low=close,
            close=close,
            prev_close=close,
            change=0,
            change_pct=0,
        )

    monkeypatch.setattr(provider, "prepare", fake_prepare)
    monkeypatch.setattr(provider, "get_candles", fake_candles)
    async def fake_quotes(symbols):
        return {symbol: await fake_quote(symbol) for symbol in symbols}

    monkeypatch.setattr(provider, "get_quote", fake_quote)
    monkeypatch.setattr(provider, "get_quotes", fake_quotes)
    monkeypatch.setattr(provider, "get_option_chain", fake_chain)
    monkeypatch.setattr("app.providers.upstox.is_cash_market_open", lambda now=None: False)
    monkeypatch.setattr("app.engine.scanner.is_cash_market_open", lambda now=None: False)

    snapshot = await engine.scan_once()
    strip = {item.symbol: item.ltp for item in snapshot.market_strip}
    assert snapshot.data_status == DataStatus.EOD
    assert snapshot.data_reason.startswith("EOD · ")
    assert snapshot.session_date
    assert snapshot.trading_plan is not None
    assert snapshot.trading_plan.session_date == snapshot.session_date
    assert strip["NIFTY"] == 25728.55
    assert strip["SENSEX"] == 83654.40
    assert strip["BANKNIFTY"] == 63909.60
    assert strip["INDIAVIX"] == 13.39
    assert strip["CRUDEOIL"] == 5412.00
    await provider.close()
