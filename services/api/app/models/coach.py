"""Saved coaching-assistant chats (FR-09, ADR-0014). Written only for members with chat-storage
consent (`member_profiles.chat_storage_consent_*`); never for an exchange the safety router
answered.

- `coach_conversations`: one row per conversation, per member. `consent_version` is the consent
  the member had given when it started.
- `coach_messages`: the member's message (`role=member`, with the client's idempotency key) and the
  assistant's reply to it (`role=assistant`, `reply_to_id`), each exactly as shown. A reply stores
  its outcome, the cues it cited (built from recorded events), the proposal it made and per-reply
  metadata (prompt version, provider, model, attempts, tokens, latency). Never prompts, raw model
  output or provider errors.

Both are per member (`user_id`, cascade on member deletion) and purged after 90 days
(`services/coaching/retention.py`).
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, str_enum


class CoachRole(StrEnum):
    member = "member"
    assistant = "assistant"


class CoachOutcome(StrEnum):
    answer = "answer"
    proposal = "proposal"
    proposal_not_made = "proposal_not_made"
    routed = "routed"
    unsupported = "unsupported"
    fallback = "fallback"


class CoachConversationRecord(Timestamps, Base):
    __tablename__ = "coach_conversations"
    # the target of coach_messages' (conversation_id, user_id) foreign key
    __table_args__ = (UniqueConstraint("id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    consent_version: Mapped[int] = mapped_column(SmallInteger)


class CoachMessageRecord(Base):
    __tablename__ = "coach_messages"
    __table_args__ = (
        # a message is filed under a conversation of the same member
        ForeignKeyConstraint(
            ["conversation_id", "user_id"],
            ["coach_conversations.id", "coach_conversations.user_id"],
            ondelete="CASCADE",
        ),
        # a reply sits in the conversation of the message it answers
        ForeignKeyConstraint(
            ["reply_to_id", "conversation_id"],
            ["coach_messages.id", "coach_messages.conversation_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "conversation_id"),
        UniqueConstraint("user_id", "idempotency_key"),
        UniqueConstraint("reply_to_id"),
        CheckConstraint("char_length(content) BETWEEN 1 AND 2400", name="content_length"),
        CheckConstraint("(role = 'member') = (outcome IS NULL)", name="outcome_on_replies"),
        CheckConstraint(
            "(role = 'member') = (idempotency_key IS NOT NULL)", name="key_on_member_messages"
        ),
        CheckConstraint(
            "(role = 'assistant') = (reply_to_id IS NOT NULL)", name="reply_has_parent"
        ),
        Index("ix_coach_messages_conversation_id_created_at", "conversation_id", "created_at"),
        Index("ix_coach_messages_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[CoachRole] = mapped_column(str_enum(CoachRole, "coach_role"))
    # exactly as shown to the member
    content: Mapped[str] = mapped_column(Text)
    outcome: Mapped[CoachOutcome | None] = mapped_column(str_enum(CoachOutcome, "coach_outcome"))
    # member messages: the client's Idempotency-Key (scoped per member)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    # assistant messages: the member message this answers
    reply_to_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # the pending version a proposal created (its live status is read from training_plans)
    proposal_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("training_plans.id", ondelete="SET NULL"), index=True
    )
    proposal_error: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    cited_cues: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    # prompt version, provider, model, result, attempts, tokens, latency: never text
    reply_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
