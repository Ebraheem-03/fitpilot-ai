"""90-day retention for saved chats (ADR-0014 §6).

Deletes every coaching message older than `RETENTION` (a reply goes with its member message) and
any conversation left with no message. Reads already hide expired messages, so this is about
the data at rest. Scheduled by `app/jobs/purge_chats.py` (M5 S7): the API runs it at start and
every 24 h; ops can run `uv run python -m app.jobs.purge_chats`. Logs counts only.
"""

import logging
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
