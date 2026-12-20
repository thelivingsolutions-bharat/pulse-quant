"""FII/DII institutional flow ingestion with demo fallback."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from app.models import FiiDiiFlowSnapshot

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


class FlowDataProvider(ABC):
    status: str = "demo"

    @abstractmethod
    async def get_flows(self) -> FiiDiiFlowSnapshot:
        raise NotImplementedError


class DemoFlowDataProvider(FlowDataProvider):
    status = "demo"

    async def get_flows(self) -> FiiDiiFlowSnapshot:
        # Coherent demo tape: FII cash selling absorbed by DII, futures still net short but covering.
        return FiiDiiFlowSnapshot(
            as_of=datetime.now(IST),
            fii_cash_net=-1842.6,
            dii_cash_net=2318.4,
            fii_cash_net_5d=-6420.0,
            dii_cash_net_5d=7885.5,
            fii_index_fut_long_ratio=0.37,
            fii_index_fut_long_ratio_change=0.034,
            fii_index_fut_net=-18640.0,
            fii_stock_fut_net=2145.0,
            fii_index_call_long=412000.0,
            fii_index_call_short=688000.0,
            fii_index_put_long=534000.0,
            fii_index_put_short=301000.0,
            source="demo",
        )


class HttpFlowDataProvider(FlowDataProvider):
    """Optional live adapter. Falls back to demo if the configured feed is unavailable."""

    def __init__(self, url: str, fallback: Optional[FlowDataProvider] = None) -> None:
        self.url = url
        self.fallback = fallback or DemoFlowDataProvider()
        self.status = "live"

    async def get_flows(self) -> FiiDiiFlowSnapshot:
        if not self.url:
            self.status = "demo"
            return await self.fallback.get_flows()
        try:
            async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "pulse-quant"}) as client:
                response = await client.get(self.url)
                response.raise_for_status()
                payload = response.json()
            demo = await self.fallback.get_flows()
            return demo.model_copy(
                update={
                    "as_of": datetime.now(IST),
                    "fii_cash_net": float(payload.get("fii_cash_net", demo.fii_cash_net)),
                    "dii_cash_net": float(payload.get("dii_cash_net", demo.dii_cash_net)),
                    "fii_index_fut_long_ratio": float(payload.get("fii_index_fut_long_ratio", demo.fii_index_fut_long_ratio)),
                    "fii_index_fut_long_ratio_change": float(
                        payload.get("fii_index_fut_long_ratio_change", demo.fii_index_fut_long_ratio_change)
                    ),
                    "source": "live",
                }
            )
        except Exception as exc:
            logger.warning("FII/DII feed failed, using demo flows: %s", exc)
            self.status = "demo"
            return await self.fallback.get_flows()
