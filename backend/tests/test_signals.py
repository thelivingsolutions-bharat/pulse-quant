import pytest

from app.alerts.telegram import TelegramAlerter
from app.config import Settings
from app.engine.scanner import ScanEngine
from app.models import Direction, ScoreBreakdown, SignalCategory, TradeSignal
from app.persistence.store import PersistenceStore
from app.providers.demo import DemoMarketDataProvider
from datetime import datetime, timezone


@pytest.mark.asyncio
async def test_demo_provider_quotes_and_chain():
    provider = DemoMarketDataProvider()
    quote = await provider.get_quote("NIFTY")
    candles = await provider.get_candles("NIFTY", "5m", 60)
    chain = await provider.get_option_chain("NIFTY")
    assert quote.ltp > 0
    assert len(candles) == 60
    assert chain.pcr > 0
    assert chain.call_wall > 0 and chain.put_wall > 0
    assert len(chain.strikes) >= 10


@pytest.mark.asyncio
async def test_scanner_produces_dashboard_snapshot():
    settings = Settings(demo_mode=True, signal_score_threshold=55, scan_interval_seconds=60)
    store = PersistenceStore(settings)
    engine = ScanEngine(settings=settings, provider=DemoMarketDataProvider(), store=store, alerter=TelegramAlerter(settings))
    snapshot = await engine.scan_once()
    assert snapshot.market_strip
    assert snapshot.breadth.advances + snapshot.breadth.declines + snapshot.breadth.unchanged == 50
    assert snapshot.nifty_options.strikes
    assert snapshot.sensex_options.strikes
    assert snapshot.sectors
    assert snapshot.events
    assert snapshot.data_status.value == "demo"
    for signal in snapshot.signals:
        assert signal.confluence_score >= 55
        assert signal.stop_loss != signal.entry
        assert signal.reasons


@pytest.mark.asyncio
async def test_telegram_dedup_without_credentials():
    settings = Settings(telegram_bot_token="", telegram_chat_id="", telegram_min_score=70, telegram_signal_cooldown_seconds=900)
    alerter = TelegramAlerter(settings)
    signal = TradeSignal(
        id="abc",
        category=SignalCategory.NIFTY_OPTIONS,
        instrument="NIFTY",
        display_name="Nifty 50",
        direction=Direction.CALL,
        strike=24850,
        option_type="CE",
        entry=120,
        stop_loss=96,
        target_1=150,
        target_2=170,
        target_3=190,
        risk_reward=2.1,
        confluence_score=81,
        htf_bias="bullish",
        ltf_trigger="momentum_ignition_long",
        breakdown=ScoreBreakdown(
            htf_trend=20,
            ltf_trigger=20,
            option_chain=15,
            sector_breadth=12,
            financials=7,
            news_event=5,
            total=79,
        ),
        reasons=["EMA stack bullish"],
        generated_at=datetime.now(timezone.utc),
    )
    first = await alerter.dispatch_signal(signal)
    second = await alerter.dispatch_signal(signal)
    assert first is False
    assert second is False
    assert "PULSE QUANT" in alerter.format_signal(signal)


@pytest.mark.asyncio
async def test_memory_journal():
    store = PersistenceStore(Settings(supabase_url="", supabase_service_role_key=""))
    row = await store.journal_outcome("sig-1", "target_1", 24.5, "demo")
    assert row["outcome"] == "target_1"
    assert store.backend == "memory"
