"""Bulk and block deal ingestion with a realistic demo book."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import httpx

from app.models import BulkBlockDeal

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


class DealDataProvider(ABC):
    status: str = "demo"

    @abstractmethod
    async def get_deals(self) -> List[BulkBlockDeal]:
        raise NotImplementedError


class DemoDealDataProvider(DealDataProvider):
    status = "demo"

    async def get_deals(self) -> List[BulkBlockDeal]:
        now = datetime.now(IST).replace(hour=15, minute=42, second=0, microsecond=0)
        rows = [
            ("d1", "HDFCBANK", "block", "BUY", 1850000, 1742.5, 321.4, "HDFC Mutual Fund", "domestic_mf", 0.18, 0.11),
            ("d2", "ICICIBANK", "bulk", "BUY", 920000, 1284.0, 118.1, "SBI Mutual Fund", "domestic_mf", 0.09, 0.04),
            ("d3", "INFY", "block", "SELL", 740000, 1888.0, 139.7, "Government of Singapore", "fii", -0.42, -0.28),
            ("d4", "SBIN", "bulk", "BUY", 2100000, 809.5, 170.0, "LIC of India", "insurance", 0.22, 0.15),
            ("d5", "RELIANCE", "block", "BUY", 610000, 1281.0, 78.1, "Nippon India MF", "domestic_mf", 0.12, 0.06),
            ("d6", "TATAMOTORS", "bulk", "BUY", 1450000, 784.0, 113.7, "Morgan Stanley Asia", "fii", 0.31, 0.19),
            ("d7", "HINDUNILVR", "bulk", "SELL", 280000, 2476.0, 69.3, "Goldman Sachs India", "fii", -0.36, -0.21),
            ("d8", "M&M", "block", "BUY", 190000, 3118.0, 59.2, "Kotak Mahindra MF", "domestic_mf", 0.14, 0.08),
            ("d9", "BHARTIARTL", "bulk", "BUY", 530000, 1638.0, 86.8, "ICICI Prudential MF", "domestic_mf", 0.07, 0.03),
            ("d10", "AXISBANK", "bulk", "SELL", 870000, 1158.0, 100.7, "Citigroup Global", "fii", -0.27, -0.16),
        ]
        deals: List[BulkBlockDeal] = []
        for idx, row in enumerate(rows):
            deals.append(
                BulkBlockDeal(
                    id=row[0],
                    symbol=row[1],
                    deal_type=row[2],
                    side=row[3],
                    quantity=row[4],
                    price=row[5],
                    value_cr=row[6],
                    counterparty=row[7],
                    institution_quality=row[8],
                    vs_close_pct=row[9],
                    vs_vwap_pct=row[10],
                    traded_at=now - timedelta(minutes=idx * 7),
                )
            )
        return deals


class HttpDealDataProvider(DealDataProvider):
    def __init__(self, url: str, fallback: Optional[DealDataProvider] = None) -> None:
        self.url = url
        self.fallback = fallback or DemoDealDataProvider()
        self.status = "live"

    async def get_deals(self) -> List[BulkBlockDeal]:
        if not self.url:
            self.status = "demo"
            return await self.fallback.get_deals()
        try:
            async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "pulse-quant"}) as client:
                response = await client.get(self.url)
                response.raise_for_status()
                payload = response.json()
            rows = payload if isinstance(payload, list) else payload.get("deals", [])
            deals = [BulkBlockDeal.model_validate(row) for row in rows]
            if not deals:
                raise ValueError("empty deal feed")
            return deals
        except Exception as exc:
            logger.warning("Bulk/block feed failed, using demo deals: %s", exc)
            self.status = "demo"
            return await self.fallback.get_deals()
