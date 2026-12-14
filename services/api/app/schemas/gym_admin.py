"""Joining a gym and running it (FR-11, ADR-0016 §1, §2, §6; M5 S2). Mirror of
packages/exercise-contracts/src/gym-admin.ts; the zod schemas are the source of truth and
tests/test_gym_admin_contract_parity.py fails when the two drift.

An admin sees membership facts and engagement counts only: no profile, nutrition, plan or health
fields, and no names beyond the `display_name` each member chose for this gym.
"""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from app.schemas.gym import (
    JOIN_CODE_PATTERN,
    AuditEventView,
    DisplayName,
    MembershipStatus,
    UserRole,
    _Strict,
)

# GYM_ADMIN_LIMITS in gym-admin.ts
GYM_NAME = (1, 120)
MEMBER_PAGE = (100, 200)  # default, max
AUDIT_PAGE = (50, 200)
ENGAGEMENT_DAYS = 30
ANALYTICS_WEEKS = 8

AssignableRole = Literal["member", "trainer"]
Count = Annotated[int, Field(ge=0)]
GymName = Annotated[str, StringConstraints(min_length=1, max_length=GYM_NAME[1])]


# --- member side ---------------------------------------------------------------------------------


class MyTrainer(_Strict):
    display_name: DisplayName | None
    assigned_at: AwareDatetime


class MyGymMembership(_Strict):
    membership_id: UUID
    gym_id: UUID
    gym_name: GymName
    display_name: DisplayName | None
    status: MembershipStatus
    sharing_consented_at: AwareDatetime | None
    joined_at: AwareDatetime
    trainer: MyTrainer | None


class MyGymMemberships(_Strict):
    memberships: Annotated[list[MyGymMembership], Field(max_length=1)]


# --- platform admin ------------------------------------------------------------------------------


class GymCreateRequest(_Strict):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=GYM_NAME[0], max_length=120)
    ]


class GymAdminAppointRequest(_Strict):
    user_id: UUID


class GymSummary(_Strict):
    id: UUID
    name: GymName
    created_at: AwareDatetime


class GymSummaryList(_Strict):
    gyms: list[GymSummary]


# --- gym admin -----------------------------------------------------------------------------------


class AssignedTrainer(_Strict):
    trainer_id: UUID
    display_name: DisplayName | None
    assignment_id: UUID
    assigned_at: AwareDatetime


class AdminMemberRow(_Strict):
    membership_id: UUID
    user_id: UUID
    display_name: DisplayName | None
    role: UserRole
    status: MembershipStatus
    joined_at: AwareDatetime
    sharing_consent: bool
    trainer: AssignedTrainer | None
    sessions_last_30_days: Count
    last_workout_at: AwareDatetime | None


class AdminMemberPage(_Strict):
    members: Annotated[list[AdminMemberRow], Field(max_length=MEMBER_PAGE[1])]
    total: Count
    limit: Annotated[int, Field(ge=1, le=MEMBER_PAGE[1])]
    offset: Count


class MembershipStatusUpdate(_Strict):
    status: MembershipStatus


class TrainerAssignmentRequest(_Strict):
    trainer_id: UUID


class RoleChangeRequest(_Strict):
    role: AssignableRole


class JoinCodeView(_Strict):
    gym_id: UUID
    join_code: Annotated[str, StringConstraints(pattern=JOIN_CODE_PATTERN)]


class AdminAuditEvent(AuditEventView):
    actor_display_name: DisplayName | None


class AdminAuditEventPage(_Strict):
    events: Annotated[list[AdminAuditEvent], Field(max_length=AUDIT_PAGE[1])]
    next_before: AwareDatetime | None


class WeeklySessions(_Strict):
    week_start: date
    sessions_completed: Count


class GymAnalytics(_Strict):
    gym_id: UUID
    generated_at: AwareDatetime
    members_active: Count
    members_paused: Count
    members_cancelled: Count
    trainers: Count
    members_without_trainer: Count
    sessions_per_week: Annotated[
        list[WeeklySessions], Field(min_length=ANALYTICS_WEEKS, max_length=ANALYTICS_WEEKS)
    ]
    open_escalations: Count
