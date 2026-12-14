"""The 90-day chat purge, scheduled (FR-09, ADR-0014 §6, M5 S7).

- At API start the lifespan starts `purge_loop`: one purge straight away, then one every
  `CHAT_PURGE_INTERVAL_S` (24 h). It runs in a worker thread, so a slow purge never blocks
  requests, and a failing one is logged (error class only) and retried after an hour: the loop
  can't take the app down. `CHAT_PURGE_ENABLED=false` turns it off (tests, or when the host runs
  the CLI from a cron job instead).
- Ops, any time: `uv run python -m app.jobs.purge_chats` (from services/api).

Each API process runs its own loop; the purge is two idempotent DELETEs, so two processes
purging at once only find nothing left to delete. Logs carry counts only (`coach.purged`).
"""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager

from sqlalchemy.orm import Session

from app.core.logging import log_event, unlinked
from app.services.coaching.retention import Purged, purge_expired_messages

logger = logging.getLogger("fitpilot.jobs")

SessionFactory = Callable[[], AbstractContextManager[Session]]


def _default_sessions() -> AbstractContextManager[Session]:
    from app.core.db import _session_factory

    return _session_factory()()


def purge_tick(sessions: SessionFactory = _default_sessions) -> Purged | None:
    """One purge in its own session. Never raises: a failure is logged and the next tick retries."""
    try:
        with unlinked(), sessions() as db:
            return purge_expired_messages(db)
    except Exception as e:
        with unlinked():
            log_event(logger, "coach.purge_failed", logging.ERROR, error=type(e).__name__)
        return None


# After a failed purge (the DB was down, or the API booted before `alembic upgrade head`), try
# again sooner than a whole interval.
RETRY_AFTER_FAILURE_S = 3600.0


async def purge_loop(
    interval_s: float,
    tick: Callable[[], Purged | None] = purge_tick,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Purge now, then every `interval_s` (sooner after a failure), until cancelled."""
    while True:
        purged = await asyncio.to_thread(tick)
        await sleep(interval_s if purged is not None else min(interval_s, RETRY_AFTER_FAILURE_S))


def main() -> int:
    purged = purge_tick()
    if purged is None:
        print("purge failed; see the log", file=sys.stderr)
        return 1
    print(f"purged {purged.messages} messages and {purged.conversations} conversations")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
