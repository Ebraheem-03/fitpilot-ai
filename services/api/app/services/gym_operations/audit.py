"""The audit trail writer (FR-11, ADR-0016 §6). Every significant gym action calls `record` in the
same transaction as the change it describes, so the event and the change commit (or roll back)
together; `record` never commits.

Rows are append-only (migration 0011: no UPDATE/DELETE/TRUNCATE grant, and triggers that refuse
them). Metadata is ids, codes, numbers and booleans only: no display names, notes, reasons or any
other free text, because gym admins read the trail and it outlives the member's own data.
`validate_metadata` enforces that on keys (no `note`, `reason`, `name`, ... unless the key is an
`_id` / `_code`) and on values (strings must look like codes or uuids).
"""

import math
import re
import uuid
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditActorRole, AuditEvent, User
from app.repositories import gym_operations as repo

ACTION = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")
TARGET_TYPE = re.compile(r"^[a-z][a-z_]*$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
# lower-case code: "paused", "plan.needs_review", "issue:equipment", "v1"
_CODE_VALUE = re.compile(r"^[a-z0-9][a-z0-9_.:\-]{0,63}$")
_UUID_VALUE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# words that mark a key as free text; allowed only as part of an `_id(s)` / `_code(s)` key
_FREE_TEXT_WORDS = frozenset(
    {
        "note",
        "notes",
        "reason",
        "name",
        "names",
        "display",
        "text",
        "message",
        "comment",
        "comments",
        "description",
        "email",
        "content",
        "body",
        "title",
        "label",
    }
)
_SAFE_SUFFIXES = ("_id", "_ids", "_code", "_codes")
MAX_KEYS = 20
MAX_LIST = 50


class AuditMetadataError(ValueError):
    """Metadata that isn't ids, codes, numbers or booleans. A programming error, not user input."""


Scalar = str | int | float | bool | None


def _key_ok(key: str) -> bool:
    if not _KEY.match(key):
        return False
    if key.endswith(_SAFE_SUFFIXES) or key.startswith("has_"):
        return True
    return not (set(key.split("_")) & _FREE_TEXT_WORDS)


def _scalar(key: str, value: object) -> Scalar:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AuditMetadataError(f"metadata {key!r}: not a finite number")
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, StrEnum):
        value = value.value
    if isinstance(value, str) and (_CODE_VALUE.match(value) or _UUID_VALUE.match(value)):
        return value
    # the value itself is never echoed: it may be exactly the text that must not be stored
    raise AuditMetadataError(f"metadata {key!r}: only ids, codes, numbers and booleans")


def validate_metadata(metadata: Mapping[str, object] | None) -> dict[str, Any]:
    """The JSON-ready metadata (uuids as strings), or AuditMetadataError."""
    if not metadata:
        return {}
    if len(metadata) > MAX_KEYS:
        raise AuditMetadataError(f"metadata: at most {MAX_KEYS} keys")
    out: dict[str, Any] = {}
    for key, value in metadata.items():
        if not isinstance(key, str) or not _key_ok(key):
            raise AuditMetadataError(f"metadata key {key!r} looks like free text or isn't a code")
        if isinstance(value, list | tuple | set | frozenset):
            if len(value) > MAX_LIST:
                raise AuditMetadataError(f"metadata {key!r}: at most {MAX_LIST} items")
            out[key] = [_scalar(key, item) for item in value]
        else:
            out[key] = _scalar(key, value)
    return out


def record(
    db: Session,
    actor: User | None,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    gym_id: uuid.UUID | None,
    metadata: Mapping[str, object] | None = None,
) -> AuditEvent:
    """Add one audit event to the caller's transaction (flushed, not committed).

    `actor=None` is the system (seed script, automatic escalation). The actor's role is taken
    from `users.role` now, so the row says what they were when they acted.
    """
    if not ACTION.match(action):
        raise AuditMetadataError(f"action {action!r} is not a dotted code")
    if not TARGET_TYPE.match(target_type):
        raise AuditMetadataError(f"target_type {target_type!r} is not a code")
    details = validate_metadata(metadata)
    return repo.add_audit_event(
        db,
        actor_id=None if actor is None else actor.id,
        actor_role=AuditActorRole.system if actor is None else AuditActorRole(actor.role.value),
        action=action,
        target_type=target_type,
        target_id=target_id,
        gym_id=gym_id,
        details=details,
    )
