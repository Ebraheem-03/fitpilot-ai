"""Gym operations (FR-11, ADR-0016). Mirror of packages/exercise-contracts/src/gym.ts; the zod
schemas are the source of truth and tests/test_gym_contract_parity.py fails when the two drift.

Shared by the admin, trainer and escalation endpoints (M5 S2-S4). Minimal on purpose: extend a
shape in gym.ts first, then here. No names or emails beyond the member's chosen `display_name`;
audit metadata is ids, codes, numbers and booleans only.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

# GYM_LIMITS in gym.ts
JOIN_CODE_LENGTH = 10
DISPLAY_NAME = (1, 40)
NOTE_LENGTH = 280
CODE_LENGTH = 64
AUDIT_METADATA_KEYS = 20
AUDIT_METADATA_LIST = 50

JOIN_CODE_PATTERN = r"^[A-HJ-KM-NP-Z2-9]{10}$"

UserRole = Literal["member", "trainer", "gym_admin", "platform_admin"]
MembershipStatus = Literal["active", "paused", "cancelled"]
AuditActorRole = Literal["member", "trainer", "gym_admin", "platform_admin", "system"]
EscalationSource = Literal["plan_needs_review", "member_request", "trainer"]
EscalationStatus = Literal["open", "acknowledged", "resolved"]

JoinCode = Annotated[str, StringConstraints(pattern=JOIN_CODE_PATTERN)]
DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=DISPLAY_NAME[0], max_length=40)
]
Code = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$", max_length=CODE_LENGTH)
]
ActionCode = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$", max_length=64)
]
TargetType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z_]*$", max_length=32)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)]
MetadataKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)]
AuditScalar = Annotated[str, Field(max_length=64)] | float | bool | None
AuditValue = (
    Annotated[str, Field(max_length=64)]
    | float
    | bool
    | None
    | Annotated[list[AuditScalar], Field(max_length=AUDIT_METADATA_LIST)]
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GymJoinRequest(_Strict):
    """POST /gyms/join: code, the name shown to that gym, and the sharing agreement."""

    join_code: JoinCode
    display_name: DisplayName
    sharing_consent: Literal[True]


class GymMembershipView(_Strict):
    id: UUID
    gym_id: UUID
    user_id: UUID
    role: UserRole
    # null only for memberships from before display names existed
    display_name: DisplayName | None
    status: MembershipStatus
    # null: the member has not agreed, so no trainer can see their data
    sharing_consented_at: AwareDatetime | None
    joined_at: AwareDatetime


class TrainerAssignmentView(_Strict):
    id: UUID
    gym_id: UUID
    trainer_id: UUID
    member_id: UUID
    created_at: AwareDatetime
    # null while active
    ended_at: AwareDatetime | None


class AuditEventView(_Strict):
    id: UUID
    created_at: AwareDatetime
    # null for the system
    actor_id: UUID | None
    actor_role: AuditActorRole
    action: ActionCode
    target_type: TargetType
    target_id: UUID
    gym_id: UUID | None
    metadata: dict[MetadataKey, AuditValue] = Field(max_length=AUDIT_METADATA_KEYS)


class EscalationView(_Strict):
    id: UUID
    gym_id: UUID
    member_id: UUID
    source: EscalationSource
    reason_code: Code
    # the member's or trainer's note; never logged
    note: Note | None
    status: EscalationStatus
    resolution_code: Code | None
    resolution_note: Note | None
    plan_id: UUID | None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    resolved_by: UUID | None
    resolved_at: AwareDatetime | None
