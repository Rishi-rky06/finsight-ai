"""Per-minute and per-day request and token counters for one provider."""

import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from finsight.llm.provider import ProviderConfig


class DailyLimitReached(Exception):
    pass


class Limits:
    def __init__(self, config: ProviderConfig, clock: Callable[[], float] = time.time):
        self.config, self.clock = config, clock
        self._recent: deque[tuple[float, int]] = deque()  # (time, tokens) in the last minute
        self._day = self._today()
        self.requests_today = 0
        self.tokens_today = 0

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), ZoneInfo(self.config.timezone)).date().isoformat()

    def day_start(self) -> datetime:
        local = datetime.fromtimestamp(self.clock(), ZoneInfo(self.config.timezone))
        return local.replace(hour=0, minute=0, second=0, microsecond=0)

    def _roll(self) -> None:
        if self._today() != self._day:
            self._day, self.requests_today, self.tokens_today = self._today(), 0, 0
        while self._recent and self._recent[0][0] <= self.clock() - 60:
            self._recent.popleft()

    def wait_seconds(self, tokens: int) -> float:
        """How long until a request of this size fits; 0 means now."""
        self._roll()
        c = self.config
        if self.requests_today + 1 > c.rpd or self.tokens_today + tokens > c.tpd:
            raise DailyLimitReached
        requests, used, wait = len(self._recent), sum(t for _, t in self._recent), 0.0
        for at, spent in self._recent:
            if requests + 1 <= c.rpm and used + tokens <= c.tpm:
                break
            requests, used, wait = requests - 1, used - spent, at + 60 - self.clock()
        return max(0.0, wait)

    def record(self, tokens: int) -> None:
        self._roll()
        self._recent.append((self.clock(), tokens))
        self.requests_today += 1
        self.tokens_today += tokens

    def mark_day_exhausted(self) -> None:
        self._roll()
        self.requests_today = self.config.rpd

    def quota_left(self) -> dict:
        self._roll()
        next_day = self.day_start() + timedelta(days=1)
        return {"requests_left": max(0, self.config.rpd - self.requests_today),
                "requests_per_day": self.config.rpd, "resets_at": next_day.isoformat()}
