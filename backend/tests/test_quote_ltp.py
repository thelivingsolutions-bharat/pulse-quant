from datetime import datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.models import Candle, Quote
from app.providers.upstox import UpstoxMarketDataProvider, candles_through_session, normalize_candles

IST = timezone(timedelta(hours=5, minutes=30))


def test_candle_normalize_sorts_and_dedupes_latest_session():
    older = Candle(ts=datetime(2026, 12, 17, tzinfo=IST), open=1, high=1, low=1, close=83586.55, volume=0)
    stale_dup = Candle(ts=datetime(2026, 12, 18, tzinfo=IST), open=1, high=1, low=1, close=83000, volume=0)
    latest = Candle(ts=datetime(2026, 12, 18, tzinfo=IST), open=1, high=1, low=1, close=83912.12, volume=0)
    future = Candle(ts=datetime(2026, 12, 19, tzinfo=IST), open=1, high=1, low=1, close=1, volume=0)
    ordered = normalize_candles([stale_dup, older, latest])
    assert [candle.close for candle in ordered] == [83586.55, 83912.12]
    kept = candles_through_session([future, latest, older], datetime(2026, 12, 18).date())
    assert kept[-1].close == 83912.12
    assert kept[-1].ts.date().isoformat() == "2026-12-18"


@pytest.mark.asyncio
async def test_quote_ltp_preferred_for_sensex_and_crude(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    quotes = {
        "SENSEX": Quote(
            symbol="SENSEX",
            name="Sensex",
            ltp=83912.12,
            open=83694.27,
            high=83987.30,
            low=83170.22,
            close=83912.12,
            prev_close=83586.55,
            change=325.57,
            change_pct=0.39,
        ),
        "CRUDEOIL": Quote(
            symbol="CRUDEOIL",
            name="MCX Crude Oil",
            ltp=7538.0,
            open=7479.0,
            high=7574.0,
            low=7412.0,
            close=7538.0,
            prev_close=7489.0,
            change=49.0,
            change_pct=0.65,
        ),
    }

    async def fake_quote(symbol):
        return quotes[symbol]

    async def fail_candles(*_args, **_kwargs):
        raise AssertionError("daily settlement candle must not override a quote LTP")

    monkeypatch.setattr(provider, "_market_quote", fake_quote)
    monkeypatch.setattr(provider, "get_candles", fail_candles)

    sensex = await provider.get_quote("SENSEX")
    crude = await provider.get_quote("CRUDEOIL")
    assert sensex.ltp == 83912.12
    assert sensex.change_pct == 0.39
    assert crude.ltp == 7538.0
    assert crude.change == 49.0
    assert crude.change_pct == 0.65
    assert "SENSEX" in provider.real_quotes
    assert "CRUDEOIL" in provider.real_quotes
    await provider.close()


@pytest.mark.asyncio
async def test_missing_quote_falls_back_to_last_session_trade_not_settlement(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    friday = datetime(2026, 12, 18, 23, 54, tzinfo=IST)

    async def no_quote(symbol):
        raise ValueError("quote returned no price")

    async def fake_candles(symbol, timeframe, limit=120):
        provider._candle_ok[(symbol, timeframe)] = True
        if timeframe == "1d":
            return [
                Candle(ts=friday - timedelta(days=1), open=7292, high=7555, low=7292, close=7489, volume=1),
                Candle(ts=friday, open=7479, high=7574, low=7412, close=7529, volume=2),
            ]
        return [
            Candle(ts=friday - timedelta(minutes=1), open=7528, high=7528, low=7527, close=7528, volume=1),
            Candle(ts=friday, open=7528, high=7538, low=7528, close=7538, volume=1),
        ]

    monkeypatch.setattr(provider, "_market_quote", no_quote)
    monkeypatch.setattr(provider, "get_candles", fake_candles)
    quote = await provider.get_quote("CRUDEOIL")
    assert quote.ltp == 7538.0
    assert quote.prev_close == 7489.0
    assert quote.change == 49.0
    await provider.close()
