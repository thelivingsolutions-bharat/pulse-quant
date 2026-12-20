"""Small in-memory rate limit for expensive scan and plan writes."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException, Request

_HITS: Dict[str, Deque[float]] = defaultdict(deque)
WINDOW_SECONDS = 60.0
MAX_HITS = 6


def reset_rate_limits() -> None:
    _HITS.clear()


def limit_expensive(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    key = f"{client}:{request.url.path}"
    now = time.monotonic()
    hits = _HITS[key]
    while hits and now - hits[0] > WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= MAX_HITS:
        raise HTTPException(status_code=429, detail="Too many scan requests")
    hits.append(now)
