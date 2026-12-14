"""Writes the hourly `privacy.counts` line from a background task (ADR-0014 §8, M5 review).

`PrivacyCounters.increment` only counts. If the line were written by the request whose increment
crossed the window's end, its place in the log, right next to that request's linked lines, would
tell who triggered a counted (health) event. So the API's lifespan runs `privacy_flush_loop`: it
sleeps until the current window ends, writes the aggregate (unlinked, outside any request) and
starts the next window. The lifespan also flushes once at shutdown. A failing flush is logged
(error class only) and the loop carries on.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.core.logging import PrivacyCounters, log_event, unlinked

logger = logging.getLogger("fitpilot.jobs")

# Never spin: even a window that is already over waits this long before the next check.
MIN_SLEEP_S = 1.0


async def privacy_flush_loop(
    counters: PrivacyCounters,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Flush each window when it ends, until cancelled."""
    while True:
        await sleep(max(MIN_SLEEP_S, counters.seconds_until_due()))
        try:
            counters.flush_if_due()
        except Exception as e:
            with unlinked():
                log_event(logger, "privacy.flush_failed", logging.ERROR, error=type(e).__name__)
