"""Account export and deletion (FR-01, ADR-0007, M5 S7). Mirror of
packages/exercise-contracts/src/account.ts; tests/test_account_contract_parity.py fails when the two
drift.

`AccountExport` is everything FitPilot's database holds about the caller. Our DB holds no names or
emails (ADR-0007); audit events are the gyms' trail (ids only) and are not part of the export.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.coach import CoachMessage
from app.schemas.gym import (
    Code,
    EscalationSource,
    EscalationStatus,
    MembershipStatus,
    Note,
    UserRole,
)
from app.schemas.nutrition import MealPlanOut, NutritionPreferencesOut
from app.schemas.plan import TrainingPlanOut
from app.schemas.profile import Equipment
from app.schemas.session import SessionSummary

ACCOUNT_EXPORT_FORMAT_VERSION = 1
ACCOUNT_DELETE_CONFIRMATION = "DELETE"

Goal = Literal["general_fitness", "strength", "muscle_gain", "fat_loss", "mobility"]
ExperienceLevel = Literal["beginner", "intermediate", "advanced"]
UserStatus = Literal["active", "suspended"]
SessionStatus = Literal["started", "completed"]
Count = Annotated[int, Field(ge=0)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AccountDeletionRequest(_Strict):
    """DELETE /users/me body: the literal word DELETE."""

    confirm: Literal["DELETE"]


class ConsentRecord(_Strict):
    consented_at: AwareDatetime
    version: int = Field(gt=0)


class ExportedProfile(_Strict):
    primary_goal: Goal
    experience_level: ExperienceLevel
    days_per_week: int | None = Field(ge=1, le=7)
    session_minutes: int | None = Field(ge=10, le=180)
    equipment: list[Equipment]
    created_at: AwareDatetime
    updated_at: AwareDatetime


class SessionEventCounts(_Strict):
    total: Count
    rep_completed: Count
    feedback_shown: Count
    feedback_acknowledged: Count
    feedback_dismissed: Count
    tracking_degraded: Count
    set_completed: Count
    set_logged: Count
    exercise_skipped: Count


class ExportedWorkoutSession(_Strict):
    id: UUID
    status: SessionStatus
    training_plan_id: UUID | None
    plan_day_index: int | None = Field(ge=0)
    gym_id: UUID | None
    started_at: AwareDatetime
    completed_at: AwareDatetime | None
    perceived_difficulty: int | None = Field(ge=1, le=10)
    note: str | None = Field(max_length=500)
    summary: SessionSummary | None
    event_counts: SessionEventCounts


class ExportedPerformanceRecord(_Strict):
    id: UUID
    session_id: UUID
    gym_id: UUID | None
    exercise_id: str = Field(min_length=1, max_length=64)
    skipped: bool
    tracked: bool
    set_count: Count
    total_reps: Count
    total_duration_s: Count
    avg_tracking_confidence: float | None = Field(ge=0, le=1)
    tracking_degraded_ms: Count
    cue_count: Count
    cue_counts: dict[Annotated[str, Field(max_length=64)], Count]
    created_at: AwareDatetime


class ExportedCoachConversation(_Strict):
    id: UUID
    created_at: AwareDatetime
    consent_version: int = Field(gt=0)
    messages: list[CoachMessage]


class ExportedGymMembership(_Strict):
    gym_id: UUID
    gym_name: str = Field(min_length=1, max_length=120)
    display_name: str | None = Field(max_length=40)
    status: MembershipStatus
    joined_at: AwareDatetime
    sharing_consented_at: AwareDatetime | None


class ExportedEscalation(_Strict):
    """`EscalationView` without `resolved_by`: no other person's id in the member's export (the
    notes stay: the export is the member's full record under the right of access)."""

    id: UUID
    gym_id: UUID
    member_id: UUID
    source: EscalationSource
    reason_code: Code
    note: Note | None
    status: EscalationStatus
    resolution_code: Code | None
    resolution_note: Note | None
    plan_id: UUID | None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    resolved_at: AwareDatetime | None


class ExportedAccount(_Strict):
    id: UUID
    role: UserRole
    status: UserStatus
    created_at: AwareDatetime


class ExportedConsents(_Strict):
    tracking_data: ConsentRecord | None
    chat_storage: ConsentRecord | None
    chat_history_cleared_at: AwareDatetime | None


class AccountExport(_Strict):
    format_version: int = Field(ge=ACCOUNT_EXPORT_FORMAT_VERSION, le=ACCOUNT_EXPORT_FORMAT_VERSION)
    exported_at: AwareDatetime
    account: ExportedAccount
    profile: ExportedProfile | None
    consents: ExportedConsents
    training_plans: list[TrainingPlanOut]
    workout_sessions: list[ExportedWorkoutSession]
    performance_records: list[ExportedPerformanceRecord]
    nutrition_preferences: NutritionPreferencesOut | None
    meal_plans: list[MealPlanOut]
    coach_conversations: list[ExportedCoachConversation]
    gym_memberships: list[ExportedGymMembership]
    escalations: list[ExportedEscalation]
