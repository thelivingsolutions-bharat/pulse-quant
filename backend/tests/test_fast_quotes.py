import pytest

from app.config import Settings
from app.engine.scanner import FETCHING_UPSTOX, ScanEngine
from app.models import DataStatus, Quote
from app.providers.upstox import UpstoxMarketDataProvider


def test_live_key_loading_snapshot_has_no_demo_prices():
    engine = ScanEngine(settings=Settings(upstox_api_key="single-key-token"))
    snapshot = engine.loading_snapshot()
    assert snapshot.market_strip == []
    assert snapshot.data_reason == FETCHING_UPSTOX
    assert snapshot.trading_plan is None
    assert "Waiting for Upstox" not in snapshot.data_reason


@pytest.mark.asyncio
async def test_batched_quotes_request_comma_separated_keys(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    seen = {}

    async def fake_prepare():
        provider._prepared = True
        provider._circuit_open = False
        provider._instrument_cache["NIFTY"] = "NSE_INDEX|Nifty 50"
        provider._instrument_cache["BANKNIFTY"] = "NSE_INDEX|Nifty Bank"

    async def fake_get(path, params=None):
        seen["path"] = path
        seen["params"] = params
        return {
            "NSE_INDEX:Nifty 50": {
                "instrument_token": "NSE_INDEX|Nifty 50",
                "last_price": 25728.55,
                "net_change": 68.3,
                "ohlc": {"open": 25709.6, "high": 25819.6, "low": 25543.3, "close": 25660.25},
            },
            "NSE_INDEX:Nifty Bank": {
                "instrument_token": "NSE_INDEX|Nifty Bank",
                "last_price": 63909.6,
                "net_change": 329.85,
                "ohlc": {"open": 63697.2, "high": 64037.0, "low": 63229.0, "close": 63579.75},
            },
        }

    monkeypatch.setattr(provider, "prepare", fake_prepare)
    monkeypatch.setattr(provider, "_get", fake_get)
    quotes = await provider.get_quotes(["NIFTY", "BANKNIFTY"])
    assert seen["path"] == "/v2/market-quote/quotes"
    assert "NSE_INDEX|Nifty 50" in seen["params"]["instrument_key"]
    assert "," in seen["params"]["instrument_key"]
    assert quotes["NIFTY"].ltp == 25728.55
    assert quotes["BANKNIFTY"].ltp == 63909.6
    assert quotes["BANKNIFTY"].ltp != 52665.21
    await provider.close()


@pytest.mark.asyncio
async def test_fast_quotes_publish_real_strip_without_demo_bank_nifty(monkeypatch):
    settings = Settings(upstox_api_key="single-key-token")
    provider = UpstoxMarketDataProvider(settings)
    engine = ScanEngine(settings=settings, provider=provider)
    engine.latest = engine.loading_snapshot()

    async def fake_quotes(symbols):
        rows = {}
        prices = {"NIFTY": 25728.55, "SENSEX": 83912.12, "BANKNIFTY": 63909.6, "INDIAVIX": 13.39, "CRUDEOIL": 7538.0}
        for symbol in symbols:
            ltp = prices.get(symbol, 1000.0)
            provider.real_quotes.add(symbol)
            rows[symbol] = Quote(
                symbol=symbol,
                name=symbol,
                ltp=ltp,
                open=ltp,
                high=ltp,
                low=ltp,
                close=ltp,
                prev_close=ltp,
                change=0,
                change_pct=0.52 if symbol == "BANKNIFTY" else 0,
            )
        return rows

    monkeypatch.setattr(provider, "get_quotes", fake_quotes)
    monkeypatch.setattr("app.engine.scanner.is_cash_market_open", lambda now=None: False)
    await engine.publish_fast_quotes()
    strip = {item.symbol: item.ltp for item in engine.latest.market_strip}
    assert strip["BANKNIFTY"] == 63909.6
    assert strip["NIFTY"] == 25728.55
    assert engine.latest.data_status == DataStatus.EOD
    assert 52665.21 not in strip.values()
    await provider.close()
