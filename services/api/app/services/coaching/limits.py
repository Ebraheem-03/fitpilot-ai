"""In-process limits for the assistant (ADR-0014 §2 and §12).

- `MessageLimiter`: messages per member per rolling 24 h (`COACH_MESSAGES_PER_DAY`).
- `ReplayCache`: replies that were not stored because saving is off (or the conversation was
  deleted while answering), kept in memory for `REPLAY_TTL` so a retried request with the same
  Idempotency-Key gets the same reply without a second model call or a second proposal. Never
  written anywhere. Exchanges the safety router answered are never put here (ADR-0014 §8). Each
  entry keeps the request it answered, so the same key with another body can be refused.

Both live in this process only, like the budget ledger (ADR-0006): correct with one API worker,
reset on restart. A shared store is needed before scaling out (M5). Keys are member ids and
client keys: nothing here is logged.
"""

import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import timedelta
from functools import lru_cache

from app.schemas.coach import CoachReply

WINDOW = timedelta(hours=24)
REPLAY_TTL = timedelta(minutes=10)
_MAX_CACHED = 10_000

Clock = Callable[[], float]
# what a reply answered: (message, conversation id as sent)
Request = tuple[str, uuid.UUID | None]


class MessageLimiter:
    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[uuid.UUID, deque[float]] = {}
        self._lock = threading.Lock()

    def take(self, user_id: uuid.UUID, max_per_day: int) -> int | None:
        """Count one message; None if allowed, else the seconds until the oldest ages out."""
        now = self._clock()
        window = WINDOW.total_seconds()
        with self._lock:
            hits = self._hits.setdefault(user_id, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= max_per_day:
                return max(1, math.ceil(hits[0] + window - now))
            hits.append(now)
            return None


class ReplayCache:
    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._items: dict[tuple[uuid.UUID, str], tuple[float, Request, CoachReply]] = {}
        self._lock = threading.Lock()

    def get(self, user_id: uuid.UUID, key: str) -> tuple[Request, CoachReply] | None:
        with self._lock:
            item = self._items.get((user_id, key))
            if item is None:
                return None
            if self._clock() - item[0] > REPLAY_TTL.total_seconds():
                del self._items[(user_id, key)]
                return None
            return item[1], item[2]

    def put(self, user_id: uuid.UUID, key: str, request: Request, reply: CoachReply) -> None:
        now = self._clock()
        with self._lock:
            if len(self._items) >= _MAX_CACHED:
                ttl = REPLAY_TTL.total_seconds()
                self._items = {k: v for k, v in self._items.items() if now - v[0] <= ttl}
                if len(self._items) >= _MAX_CACHED:  # still full: drop the oldest
                    oldest = min(self._items, key=lambda k: self._items[k][0])
                    del self._items[oldest]
            self._items[(user_id, key)] = (now, request, reply)


@lru_cache
def get_message_limiter() -> MessageLimiter:
    return MessageLimiter()


@lru_cache
def get_replay_cache() -> ReplayCache:
    return ReplayCache()
