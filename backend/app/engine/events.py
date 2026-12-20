"""News, earnings, and macro event radar with pre-event risk gating."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Sequence

from app.models import MarketEvent

IST = timezone(timedelta(hours=5, minutes=30))


def _ist_now() -> datetime:
    return datetime.now(IST)


def demo_events(now: datetime | None = None) -> List[MarketEvent]:
    now = now or _ist_now()
    session = now.replace(hour=9, minute=15, second=0, microsecond=0)
    return [
        MarketEvent(
            id="eia-crude",
            title="EIA Crude Oil Inventory",
            category="macro",
            impact="high",
            scheduled_at=session.replace(hour=20, minute=0),
            symbols=["CRUDEOIL"],
            summary="Weekly US crude inventory print. Expect MCX Crude volatility expansion around the release.",
            active=True,
            gating=True,
        ),
        MarketEvent(
            id="rbi-speak",
            title="RBI Governor remarks",
            category="macro",
            impact="high",
            scheduled_at=session.replace(hour=16, minute=30),
            symbols=["NIFTY", "BANKNIFTY", "SENSEX"],
            summary="Policy commentary can reprice rate-sensitive Bank Nifty and INR-linked names.",
            active=True,
            gating=True,
        ),
        MarketEvent(
            id="infy-results",
            title="INFY post-results follow-through",
            category="earnings",
            impact="medium",
            scheduled_at=session - timedelta(hours=16),
            symbols=["INFY", "NIFTYIT"],
            summary="Results already released. Watch gap retention, VWAP reclaim, and IT sector relative strength.",
            active=True,
            gating=False,
        ),
        MarketEvent(
            id="reliance-agm",
            title="Reliance retail / Jio operating update",
            category="corporate",
            impact="medium",
            scheduled_at=session.replace(hour=18, minute=0),
            symbols=["RELIANCE"],
            summary="Corporate update can spill into Nifty due to index weight.",
            active=True,
            gating=False,
        ),
        MarketEvent(
            id="cpi-india",
            title="India CPI print",
            category="macro",
            impact="high",
            scheduled_at=session + timedelta(days=1, hours=8),
            symbols=["NIFTY", "SENSEX", "INDIAVIX"],
            summary="Inflation surprise risk for Friday positioning and India VIX.",
            active=True,
            gating=True,
        ),
        MarketEvent(
            id="fii-flow",
            title="FII cash market flow",
            category="flow",
            impact="medium",
            scheduled_at=session.replace(hour=19, minute=0),
            symbols=["NIFTY"],
            summary="Provisional FII/DII cash figures. Align index option bias with institutional flow.",
            active=True,
            gating=False,
        ),
    ]


def event_risk_for_symbol(
    symbol: str,
    events: Sequence[MarketEvent],
    now: datetime | None = None,
    window_minutes: int = 45,
) -> Dict[str, object]:
    now = now or _ist_now()
    related = [e for e in events if symbol in e.symbols or (symbol in {"NIFTY", "SENSEX", "BANKNIFTY"} and "NIFTY" in e.symbols)]
    gating = False
    reasons: List[str] = []
    score = 5.0
    for event in related:
        delta = (event.scheduled_at - now).total_seconds() / 60.0
        if event.gating and abs(delta) <= window_minutes and event.impact == "high":
            gating = True
            score = 1.0
            reasons.append(f"Event gate: {event.title} within {window_minutes}m")
        elif event.category == "earnings" and event.impact in {"medium", "high"}:
            score = max(score, 4.0)
            reasons.append(f"Earnings context: {event.title}")
        elif event.impact == "high" and 0 < delta <= 180:
            score = min(score, 3.0)
            reasons.append(f"Upcoming high-impact event: {event.title}")
        else:
            reasons.append(event.title)
    if not related:
        reasons.append("No active catalyst on this instrument")
        score = 4.5
    return {"score": score, "gating": gating, "reasons": reasons, "events": related}


def market_event_caution(events: Sequence[MarketEvent], now: datetime | None = None) -> bool:
    now = now or _ist_now()
    for event in events:
        if not event.gating or event.impact != "high":
            continue
        delta = abs((event.scheduled_at - now).total_seconds()) / 60.0
        if delta <= 45:
            return True
    return False
