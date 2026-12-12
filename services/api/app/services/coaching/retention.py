"""90-day retention for saved chats (ADR-0014 §6).

    uv run python -m app.services.coaching.retention       # from services/api, e.g. a daily cron

Deletes every coaching message older than `RETENTION` (a reply goes with its member message) and
any conversation left with no message. Reads already hide expired messages, so this is about
the data at rest. Scheduling is decided with hosting (M5, ADR-0005): a host cron job, or Supabase
`pg_cron` running the same two deletes. Logs counts only.
"""

import logging
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.repositories import coach as repo
from app.services.coaching.service import RETENTION

logger = logging.getLogger("fitpilot.coach")


@dataclass(frozen=True)
class Purged:
    messages: int
    conversations: int


def purge_expired_messages(db: Session, now: datetime | None = None) -> Purged:
    cutoff = (now or datetime.now(UTC)) - RETENTION
    messages, conversations = repo.purge_before(db, cutoff)
    db.commit()
    log_event(logger, "coach.purged", messages=messages, conversations=conversations)
    return Purged(messages, conversations)


def main() -> int:  # pragma: no cover - thin CLI around the tested function
    from app.core.db import get_db

    for db in get_db():
        purged = purge_expired_messages(db)
    print(f"purged {purged.messages} messages and {purged.conversations} conversations")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
