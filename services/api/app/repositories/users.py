import hashlib
import uuid

from sqlalchemy import delete, exists, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import AccountTombstone, User


class AccountDeleted(Exception):
    """The `sub` belongs to an account that was deleted: it is never provisioned again."""


def sub_hash(user_id: uuid.UUID) -> str:
    """How a deleted account's `sub` is stored (migration 0012): sha256 of its canonical text."""
    return hashlib.sha256(str(user_id).encode()).hexdigest()


def get_or_create(db: Session, user_id: uuid.UUID) -> User:
    """Just-in-time provisioning (ADR-0007). Reads first so steady-state requests don't write;
    the ON CONFLICT insert keeps concurrent first requests safe. A tombstoned `sub` is never
    inserted (the guard is part of the INSERT itself): AccountDeleted instead."""
    user = db.get(User, user_id)
    if user is not None:
        return user
    tombstoned = exists().where(AccountTombstone.sub_hash == sub_hash(user_id))
    db.execute(
        insert(User)
        .from_select([User.id], select(literal(user_id, User.id.type)).where(~tombstoned))
        .on_conflict_do_nothing(index_elements=[User.id])
    )
    user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise AccountDeleted
    return user


def add_tombstone(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        insert(AccountTombstone)
        .values(sub_hash=sub_hash(user_id))
        .on_conflict_do_nothing(index_elements=[AccountTombstone.sub_hash])
    )


def delete_user(db: Session, user_id: uuid.UUID) -> int:
    """Delete the user row; every table keyed to it cascades (profiles, plans, sessions, events,
    performance records, nutrition, meal plans, chats, claims, memberships and through them
    trainer assignments and escalations). `audit_events` has no FK and stays (ADR-0016 §6)."""
    result = db.execute(delete(User).where(User.id == user_id))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
