"""Deleted-account tombstones (FR-01, ADR-0007 consequences, migration 0012).

When a member deletes their account we delete every row we hold for them, but Supabase Auth may
still issue tokens for the same `sub` (until the auth user is removed). Just-in-time provisioning
(`repositories/users.get_or_create`) would then quietly create a fresh, empty account. A tombstone
stops that: a token whose `sub` has one gets 403 `account_deleted`.

The key is `sha256(sub)` in hex, not the `sub` itself, so this table is not a readable list of
former members' ids (backups, exports, a curious operator). It is minimisation, not anonymity: a
`sub` is a random UUID that can be checked against the table by whoever already has it, and the
audit trail keeps plain ids by design (ADR-0016 §6). Nothing else is stored: no role, no gym.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AccountTombstone(Base):
    __tablename__ = "account_tombstones"
    __table_args__ = (CheckConstraint("sub_hash ~ '^[0-9a-f]{64}$'", name="sub_hash_hex"),)

    sub_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
