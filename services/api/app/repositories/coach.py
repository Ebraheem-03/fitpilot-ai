"""DB access for saved coaching chats (FR-09, ADR-0014) and the read-only context the assistant
gets. Every query is scoped by `user_id`: there is no lookup by conversation or message id alone,
so another member's chat can't be read by guessing an id. Reads take a `since` bound so a message
past retention is never returned, whether or not the purge has run yet.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, aliased

from app.models import (
    CoachConversationRecord,
    CoachMessageRecord,
    CoachRole,
    SessionStatus,
    TrainingPlanRecord,
    WorkoutSession,
)

# --- context ------------------------------------------------------------------------------------


def recent_completed_sessions(
    db: Session, user_id: uuid.UUID, limit: int
) -> list[tuple[uuid.UUID, datetime, dict[str, Any]]]:
    rows = db.execute(
        select(WorkoutSession.id, WorkoutSession.completed_at, WorkoutSession.summary)
        .where(
            WorkoutSession.user_id == user_id,
            WorkoutSession.status == SessionStatus.completed,
        )
        .order_by(WorkoutSession.completed_at.desc(), WorkoutSession.id.desc())
        .limit(limit)
    ).all()
    return [(sid, at, summary) for sid, at, summary in rows if at is not None and summary]


def proposal_states(
    db: Session, user_id: uuid.UUID, plan_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, str]]:
    """(version, status now) of the member's own plan versions among `plan_ids`."""
    if not plan_ids:
        return {}
    rows = db.execute(
        select(TrainingPlanRecord.id, TrainingPlanRecord.version, TrainingPlanRecord.status).where(
            TrainingPlanRecord.user_id == user_id, TrainingPlanRecord.id.in_(plan_ids)
        )
    ).all()
    return {pid: (version, status.value) for pid, version, status in rows}


# --- conversations -----------------------------------------------------------------------------


def get_conversation(
    db: Session, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> CoachConversationRecord | None:
    return db.scalar(
        select(CoachConversationRecord).where(
            CoachConversationRecord.id == conversation_id,
            CoachConversationRecord.user_id == user_id,
        )
    )


def add_conversation(
    db: Session, user_id: uuid.UUID, consent_version: int
) -> CoachConversationRecord:
    row = CoachConversationRecord(user_id=user_id, consent_version=consent_version)
    db.add(row)
    db.flush()
    return row


def touch(db: Session, conversation: CoachConversationRecord) -> None:
    db.execute(
        update(CoachConversationRecord)
        .where(CoachConversationRecord.id == conversation.id)
        .values(updated_at=func.clock_timestamp())
    )


def list_conversations(
    db: Session, user_id: uuid.UUID, since: datetime, limit: int
) -> list[tuple[CoachConversationRecord, int, datetime, str]]:
    """(conversation, live message count, last message at, first live member message), newest
    activity first. Conversations with no message inside retention are left out."""
    live = (
        select(
            CoachMessageRecord.conversation_id.label("cid"),
            func.count().label("n"),
            func.max(CoachMessageRecord.created_at).label("last_at"),
        )
        .where(CoachMessageRecord.user_id == user_id, CoachMessageRecord.created_at >= since)
        .group_by(CoachMessageRecord.conversation_id)
        .subquery()
    )
    rows = db.execute(
        select(CoachConversationRecord, live.c.n, live.c.last_at)
        .join(live, live.c.cid == CoachConversationRecord.id)
        .where(CoachConversationRecord.user_id == user_id)
        .order_by(live.c.last_at.desc())
        .limit(limit)
    ).all()
    out = []
    for conversation, n, last_at in rows:
        first = db.scalar(
            select(CoachMessageRecord.content)
            .where(
                CoachMessageRecord.conversation_id == conversation.id,
                CoachMessageRecord.user_id == user_id,
                CoachMessageRecord.role == CoachRole.member,
                CoachMessageRecord.created_at >= since,
            )
            .order_by(CoachMessageRecord.created_at)
            .limit(1)
        )
        out.append((conversation, int(n), last_at, first or ""))
    return out


def delete_conversation(db: Session, conversation: CoachConversationRecord) -> None:
    db.execute(
        delete(CoachConversationRecord).where(
            CoachConversationRecord.id == conversation.id,
            CoachConversationRecord.user_id == conversation.user_id,
        )
    )


def delete_all_conversations(db: Session, user_id: uuid.UUID) -> int:
    result = db.execute(
        delete(CoachConversationRecord).where(CoachConversationRecord.user_id == user_id)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --- messages -----------------------------------------------------------------------------------


def messages(
    db: Session, user_id: uuid.UUID, conversation_id: uuid.UUID, since: datetime, limit: int
) -> list[CoachMessageRecord]:
    """The latest `limit` live messages, oldest first. A reply sorts after its message."""
    rows = db.scalars(
        select(CoachMessageRecord)
        .where(
            CoachMessageRecord.conversation_id == conversation_id,
            CoachMessageRecord.user_id == user_id,
            CoachMessageRecord.created_at >= since,
        )
        .order_by(CoachMessageRecord.created_at.desc(), CoachMessageRecord.role.asc())
        .limit(limit)
    ).all()
    return list(reversed(rows))


def exchange_by_key(
    db: Session, user_id: uuid.UUID, key: str
) -> tuple[CoachMessageRecord, CoachMessageRecord] | None:
    """The member message sent with this Idempotency-Key and the reply to it."""
    reply = aliased(CoachMessageRecord)
    row = db.execute(
        select(CoachMessageRecord, reply)
        .join(reply, reply.reply_to_id == CoachMessageRecord.id)
        .where(
            CoachMessageRecord.user_id == user_id,
            CoachMessageRecord.idempotency_key == key,
            reply.user_id == user_id,
        )
    ).first()
    return None if row is None else (row[0], row[1])


def add_exchange(
    db: Session,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    key: str,
    member_content: str,
    reply: Mapping[str, Any],
) -> tuple[CoachMessageRecord, CoachMessageRecord]:
    asked = CoachMessageRecord(
        conversation_id=conversation_id,
        user_id=user_id,
        role=CoachRole.member,
        content=member_content,
        idempotency_key=key,
    )
    db.add(asked)
    db.flush()
    answered = CoachMessageRecord(
        conversation_id=conversation_id,
        user_id=user_id,
        role=CoachRole.assistant,
        reply_to_id=asked.id,
        **reply,
    )
    db.add(answered)
    db.flush()
    db.refresh(asked)
    db.refresh(answered)
    return asked, answered


# --- retention ----------------------------------------------------------------------------------


def purge_before(db: Session, cutoff: datetime) -> tuple[int, int]:
    """Delete every message created before `cutoff` (a reply goes with its member message), then
    conversations left without messages that saw no activity since `cutoff`."""
    deleted_messages = db.execute(
        delete(CoachMessageRecord).where(CoachMessageRecord.created_at < cutoff)
    )
    has_message = select(CoachMessageRecord.id).where(
        CoachMessageRecord.conversation_id == CoachConversationRecord.id
    )
    deleted_conversations = db.execute(
        delete(CoachConversationRecord).where(
            ~has_message.exists(), CoachConversationRecord.updated_at < cutoff
        )
    )
    return (
        int(deleted_messages.rowcount or 0),  # type: ignore[attr-defined]
        int(deleted_conversations.rowcount or 0),  # type: ignore[attr-defined]
    )
