"""Gym operations: trainer assignments, the audit trail and escalations (migration 0011, ADR-0016).

- `TrainerAssignment`: a trainer looks after a member inside one gym. Both are members of that gym
  (composite FKs onto `gym_memberships`, ON DELETE CASCADE: leaving the gym ends access at once).
  At most one active (`ended_at IS NULL`) assignment per (gym, member).
- `AuditEvent`: append-only (DB triggers refuse UPDATE, DELETE and TRUNCATE). Actor, target and gym
  are plain ids without FKs so the trail outlives the users and gyms it names. `details` (column
  `metadata`) holds ids and codes only; write rows through `services/gym_operations/audit.py`.
- `Escalation`: a request for human review (ADR-0016 §5). Keyed to the membership (CASCADE), so
  leaving the gym deletes it with its note. One unresolved `member_request` per member and gym.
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
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, str_enum

ESCALATION_NOTE_MAX = 280
_CODE = "^[a-z][a-z0-9_]*(\\.[a-z0-9_]+)*$"


class AuditActorRole(StrEnum):
    """`users.role` at the time of the action, or `system` (seed scripts, automatic escalations)."""

    member = "member"
    trainer = "trainer"
    gym_admin = "gym_admin"
    platform_admin = "platform_admin"
    system = "system"


class EscalationSource(StrEnum):
    plan_needs_review = "plan_needs_review"
    member_request = "member_request"
    trainer = "trainer"


class EscalationStatus(StrEnum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"


class TrainerAssignment(Base):
    __tablename__ = "trainer_assignments"
    __table_args__ = (
        CheckConstraint("trainer_id <> member_id", name="not_self"),
        CheckConstraint("ended_at IS NULL OR ended_at >= created_at", name="ends_after_start"),
        ForeignKeyConstraint(
            ["gym_id", "trainer_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_trainer_assignments_trainer_membership",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["gym_id", "member_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_trainer_assignments_member_membership",
            ondelete="CASCADE",
        ),
        Index(
            "uq_trainer_assignments_one_active_per_member",
            "gym_id",
            "member_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index("ix_trainer_assignments_trainer_id_gym_id", "trainer_id", "gym_id"),
        Index("ix_trainer_assignments_member_id_gym_id", "member_id", "gym_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    trainer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("(actor_role = 'system') = (actor_id IS NULL)", name="system_has_no_actor"),
        CheckConstraint("action ~ '^[a-z][a-z_]*(\\.[a-z][a-z_]*)+$'", name="action_code"),
        CheckConstraint("target_type ~ '^[a-z][a-z_]*$'", name="target_type_code"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_object"),
        Index("ix_audit_events_gym_id_created_at", "gym_id", "created_at"),
        Index("ix_audit_events_target_type_target_id", "target_type", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    # clock time, not transaction time: several events of one transaction keep their order
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
    # plain ids, no FKs: audit rows survive the deletion of the users and gyms they mention
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    actor_role: Mapped[AuditActorRole] = mapped_column(str_enum(AuditActorRole, "audit_actor_role"))
    # dotted code, e.g. "membership.status_changed"
    action: Mapped[str] = mapped_column(String(64))
    # e.g. "membership", "trainer_assignment", "escalation", "training_plan", "user", "gym"
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    gym_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # ids, codes, numbers and booleans only (audit.validate_metadata). `metadata` is reserved by
    # SQLAlchemy's declarative base, hence the attribute name.
    details: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )


class Escalation(Timestamps, Base):
    __tablename__ = "escalations"
    __table_args__ = (
        CheckConstraint(f"reason_code ~ '{_CODE}'", name="reason_code_format"),
        CheckConstraint(
            f"resolution_code IS NULL OR resolution_code ~ '{_CODE}'",
            name="resolution_code_format",
        ),
        CheckConstraint(
            f"note IS NULL OR char_length(btrim(note)) BETWEEN 1 AND {ESCALATION_NOTE_MAX}",
            name="note_length",
        ),
        CheckConstraint(
            "resolution_note IS NULL OR char_length(btrim(resolution_note)) BETWEEN 1 AND "
            f"{ESCALATION_NOTE_MAX}",
            name="resolution_note_length",
        ),
        CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)", name="resolved_has_time"
        ),
        CheckConstraint(
            "(status = 'resolved') = (resolution_code IS NOT NULL)", name="resolved_has_code"
        ),
        CheckConstraint(
            "resolution_note IS NULL OR status = 'resolved'", name="resolution_note_when_resolved"
        ),
        ForeignKeyConstraint(
            ["gym_id", "member_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_escalations_member_membership",
            ondelete="CASCADE",
        ),
        Index("ix_escalations_gym_id_status", "gym_id", "status"),
        Index("ix_escalations_member_id_gym_id", "member_id", "gym_id"),
        # asking again while a request is open or acknowledged is the same request
        Index(
            "uq_escalations_one_unresolved_member_request",
            "gym_id",
            "member_id",
            unique=True,
            postgresql_where=text("source = 'member_request' AND status <> 'resolved'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    source: Mapped[EscalationSource] = mapped_column(
        str_enum(EscalationSource, "escalation_source")
    )
    # fixed code: a plan issue code, the member's chosen reason or the trainer's
    reason_code: Mapped[str] = mapped_column(String(64))
    # the member's or trainer's note; never logged, never in audit metadata
    note: Mapped[str | None] = mapped_column(String(ESCALATION_NOTE_MAX))
    status: Mapped[EscalationStatus] = mapped_column(
        str_enum(EscalationStatus, "escalation_status"),
        default=EscalationStatus.open,
        server_default="open",
    )
    resolution_code: Mapped[str | None] = mapped_column(String(64))
    resolution_note: Mapped[str | None] = mapped_column(String(ESCALATION_NOTE_MAX))
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("training_plans.id", ondelete="SET NULL"), index=True
    )
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
