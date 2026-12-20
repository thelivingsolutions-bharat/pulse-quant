from datetime import datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.market_hours import is_cash_market_open, last_completed_session_date
from app.models import Candle
from app.providers.upstox import UpstoxMarketDataProvider

IST = timezone(timedelta(hours=5, minutes=30))


def test_sunday_is_market_closed_and_last_session_is_friday():
    sunday = datetime(2026, 12, 20, 12, 0, tzinfo=IST)
    assert sunday.weekday() == 6
    assert is_cash_market_open(sunday) is False
    assert last_completed_session_date(sunday).isoformat() == "2026-12-18"


def test_weekday_session_hours():
    monday_open = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    monday_after = datetime(2026, 12, 21, 16, 0, tzinfo=IST)
    assert is_cash_market_open(monday_open) is True
    assert is_cash_market_open(monday_after) is False
    assert last_completed_session_date(monday_after).isoformat() == "2026-12-21"


@pytest.mark.asyncio
async def test_closed_market_uses_real_eod_candles_not_demo(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    friday = datetime(2026, 12, 18, 15, 30, tzinfo=IST)
    daily = [
        Candle(ts=friday - timedelta(days=1), open=24700, high=24820, low=24640, close=24750, volume=1),
        Candle(ts=friday, open=24810, high=24940, low=24780, close=24910, volume=2),
    ]

    async def fake_candles(symbol, timeframe, limit=120):
        provider.mark_live()
        provider._candle_ok[(symbol, timeframe)] = True
        return daily[-limit:]

    async def no_quote(symbol):
        raise ValueError("quote returned no price")

    monkeypatch.setattr(provider, "get_candles", fake_candles)
    monkeypatch.setattr(provider, "_market_quote", no_quote)
    monkeypatch.setattr("app.providers.upstox.is_cash_market_open", lambda now=None: False)

    quote = await provider.get_quote("NIFTY")
    prev = await provider.get_previous_day("NIFTY")
    assert quote.ltp == 24910
    assert quote.prev_close == 24750
    assert prev["high"] == 24940
    assert prev["low"] == 24780
    assert prev["close"] == 24910
    assert provider.status == "eod"
    assert provider.status_reason == "Live (EOD / Market Closed)"
    await provider.close()


@pytest.mark.asyncio
async def test_closed_market_historical_request_uses_last_session(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    seen = {}

    async def fake_get(path, params=None):
        seen["path"] = path
        return {
            "candles": [
                ["2026-12-18T15:15:00+05:30", 24800, 24900, 24790, 24880, 1000],
                ["2026-12-18T15:00:00+05:30", 24780, 24820, 24760, 24800, 900],
            ]
        }

    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr("app.providers.upstox.is_cash_market_open", lambda now=None: False)
    monkeypatch.setattr("app.providers.upstox.last_completed_session_date", lambda now=None: datetime(2026, 12, 18).date())
    candles = await provider.get_candles("NIFTY", "15m", 10)
    assert "2026-12-18" in seen["path"]
    assert "historical-candle" in seen["path"]
    assert "%7C" in seen["path"] or "Nifty" in seen["path"]
    assert candles[-1].close == 24880
    await provider.close()
