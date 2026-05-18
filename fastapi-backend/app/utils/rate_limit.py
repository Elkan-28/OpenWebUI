"""
In-process async rate limiting (RPM / TPM). For multi-worker deployments use Redis instead.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Deque, Tuple


class AsyncSlidingWindowLimiter:
    """Sliding window for request count and optional token budget."""

    def __init__(
        self,
        max_requests_per_minute: int,
        max_tokens_per_minute: int,
        window_seconds: float = 60.0,
    ):
        self.max_rpm = max(1, max_requests_per_minute)
        self.max_tpm = max(0, max_tokens_per_minute)
        self.window = window_seconds
        self._lock = asyncio.Lock()
        self._req_ts: Deque[float] = deque()
        self._token_events: Deque[Tuple[float, int]] = deque()

    def _prune(self, now: float) -> None:
        cutoff = now - self.window
        while self._req_ts and self._req_ts[0] < cutoff:
            self._req_ts.popleft()
        while self._token_events and self._token_events[0][0] < cutoff:
            self._token_events.popleft()

    def _token_sum(self) -> int:
        return sum(t for _, t in self._token_events)

    async def acquire(self, *, estimated_tokens: int = 0) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._prune(now)
                if len(self._req_ts) >= self.max_rpm:
                    sleep_for = self.window - (now - self._req_ts[0]) + 0.01
                    await asyncio.sleep(max(sleep_for, 0.05))
                    continue
                if self.max_tpm > 0 and self._token_sum() + estimated_tokens > self.max_tpm:
                    if not self._token_events:
                        await asyncio.sleep(0.05)
                        continue
                    sleep_for = self.window - (now - self._token_events[0][0]) + 0.01
                    await asyncio.sleep(max(sleep_for, 0.05))
                    continue
                self._req_ts.append(time.monotonic())
                if estimated_tokens > 0 and self.max_tpm > 0:
                    self._token_events.append((time.monotonic(), estimated_tokens))
                return

    async def record_actual_tokens(self, total_tokens: int) -> None:
        """Optional: refine TPM with provider-reported usage (adds to window)."""
        if total_tokens <= 0 or self.max_tpm <= 0:
            return
        async with self._lock:
            self._token_events.append((time.monotonic(), total_tokens))
