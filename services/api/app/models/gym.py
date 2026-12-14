"""Gyms and memberships (blueprint §6, ADR-0016 §1).

A gym is the tenant: every gym-owned record is scoped by `gym_id`. A member joins with the gym's
`join_code` and a `display_name` shown to that gym only, and agrees (`sharing_consented_at`) that
the gym's trainers may see their plan, workout summaries and progress. Leaving deletes the
membership, which cascades to trainer assignments and escalations (migration 0011).
"""

import secrets
import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, str_enum

# No look-alikes (0/O, 1/I/L): read out loud or typed from a poster. 31^10 ≈ 8e14 codes.
JOIN_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 10
JOIN_CODE_PATTERN = "^[A-HJ-KM-NP-Z2-9]{10}$"
DISPLAY_NAME_MAX = 40


def generate_join_code() -> str:
    """A fresh random join code (also used to rotate one)."""
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


class MembershipStatus(StrEnum):
    active = "active"
    paused = "paused"
    cancelled = "cancelled"


class Gym(Timestamps, Base):
    """Tenant (blueprint §6). Every gym-owned record is scoped by `gym_id`."""

    __tablename__ = "gyms"
    __table_args__ = (
        UniqueConstraint("join_code"),
        CheckConstraint(f"join_code ~ '{JOIN_CODE_PATTERN}'", name="join_code_format"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(120))
    join_code: Mapped[str] = mapped_column(String(16), default=generate_join_code)


class GymMembership(Base):
    __tablename__ = "gym_memberships"
    __table_args__ = (
        UniqueConstraint("gym_id", "user_id"),
        CheckConstraint(
            f"display_name IS NULL OR char_length(btrim(display_name)) BETWEEN 1 AND "
            f"{DISPLAY_NAME_MAX}",
            name="display_name_length",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[MembershipStatus] = mapped_column(
        str_enum(MembershipStatus, "membership_status"),
        default=MembershipStatus.active,
        server_default="active",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # the name the member chose for this gym; null only for memberships from before migration 0011
    display_name: Mapped[str | None] = mapped_column(String(DISPLAY_NAME_MAX))
    # when the member agreed the gym's trainers may see plan, summaries and progress (ADR-0016 §1)
    sharing_consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
