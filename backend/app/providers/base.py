from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict, List, Optional

from app.models import Candle, OptionChainSnapshot, Quote


class MarketDataProvider(ABC):
    status: str = "demo"
    status_reason: str = "Demo simulation data"

    @abstractmethod
    async def get_quote(self, symbol: str) -> Quote:
        raise NotImplementedError

    @abstractmethod
    async def get_quotes(self, symbols: List[str]) -> Dict[str, Quote]:
        raise NotImplementedError

    @abstractmethod
    async def get_candles(self, symbol: str, timeframe: str, limit: int = 120) -> List[Candle]:
        raise NotImplementedError

    @abstractmethod
    async def get_option_chain(self, underlying: str) -> OptionChainSnapshot:
        raise NotImplementedError

    @abstractmethod
    async def get_previous_day(self, symbol: str) -> Dict[str, float]:
        raise NotImplementedError

    async def close(self) -> None:
        return None
