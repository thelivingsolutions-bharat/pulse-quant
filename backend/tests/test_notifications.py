import pytest

from app.alerts.notifications import NotificationCenter
from app.config import Settings
from app.models import Direction, MarketEvent, MarketRegime, ScoreBreakdown, SignalCategory, TradeSignal
from app.persistence.store import PersistenceStore
from datetime import datetime, timezone


def _signal(score: float = 82.0) -> TradeSignal:
    return TradeSignal(
        id="sig-1",
        category=SignalCategory.NIFTY_OPTIONS,
        instrument="NIFTY",
        display_name="Nifty 50",
        direction=Direction.CALL,
        strike=25800,
        option_type="CE",
        entry=120,
        stop_loss=96,
        target_1=150,
        target_2=170,
        target_3=190,
        risk_reward=2.1,
        confluence_score=score,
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


@pytest.mark.asyncio
async def test_notification_creation_and_read_state():
    settings = Settings(telegram_min_score=75, telegram_signal_cooldown_seconds=900)
    store = PersistenceStore(settings)
    center = NotificationCenter(settings, store)
    note = await center.notify_signal(_signal())
    assert note is not None
    assert note.read is False
    assert center.unread_count() == 1
    listed = center.list(unread_only=True)
    assert listed[0].id == note.id
    updated = await center.mark_read(note.id)
    assert updated is not None and updated.read is True
    assert center.unread_count() == 0
    assert center.list(unread_only=True) == []


@pytest.mark.asyncio
async def test_notification_deduplication_respects_cooldown():
    settings = Settings(telegram_min_score=75, telegram_signal_cooldown_seconds=900, telegram_event_cooldown_seconds=1800)
    store = PersistenceStore(settings)
    center = NotificationCenter(settings, store)
    first = await center.notify_signal(_signal())
    second = await center.notify_signal(_signal())
    assert first is not None
    assert second is None
    assert len(center.list()) == 1

    regime = await center.notify_regime(MarketRegime.TRENDING, "ADX expanding")
    regime_again = await center.notify_regime(MarketRegime.TRENDING, "ADX expanding")
    assert regime is not None
    assert regime_again is None

    event = MarketEvent(
        id="eia-crude",
        title="EIA Crude Oil Inventory",
        category="macro",
        impact="high",
        scheduled_at=datetime.now(timezone.utc),
        symbols=["CRUDEOIL"],
        summary="Inventory print",
        gating=True,
    )
    assert await center.notify_event(event) is not None
    assert await center.notify_event(event) is None


@pytest.mark.asyncio
async def test_mark_all_read_and_low_score_skip():
    settings = Settings(telegram_min_score=75)
    store = PersistenceStore(settings)
    center = NotificationCenter(settings, store)
    assert await center.notify_signal(_signal(score=70)) is None
    await center.notify_regime(MarketRegime.CHOPPY, "Chop filter")
    await center.notify_regime(MarketRegime.EVENT_CAUTION, "Event window")
    assert center.unread_count() == 2
    marked = await center.mark_all_read()
    assert marked == 2
    assert center.unread_count() == 0
    assert all(note.read for note in center.list())
