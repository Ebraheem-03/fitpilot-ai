"""Gym operations (FR-11, ADR-0016). Mirror of packages/exercise-contracts/src/gym.ts; the zod
schemas are the source of truth and tests/test_gym_contract_parity.py fails when the two drift.

Shared by the admin, trainer and escalation endpoints (M5 S2-S4). Minimal on purpose: extend a
shape in gym.ts first, then here. No names or emails beyond the member's chosen `display_name`;
audit metadata is ids, codes, numbers and booleans only.
"""

from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.exercise import Prescription
from app.schemas.plan import EDITS, REASON_LENGTH, PlanEdit, PlanSource, PlanStatus, TrainingPlanOut
from app.schemas.progress import ProgressSummary
from app.schemas.session import (
    Difficulty,
    ExerciseId,
    SessionSummary,
    SkipReason,
    SummaryCue,
    SummarySet,
    SummaryTrackingSpan,
)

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


# --- Trainer API (M5 S3, FR-11, FR-10, FR-02; ADR-0016 §3-§4) ------------------------------------

# TRAINER_LIMITS in gym.ts
RECENT_SESSIONS = 10
PLAN_VERSIONS = 50
SESSION_WINDOW_DAYS = 30

TrainerPlanStatus = Literal["active", "needs_review", "none"]
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=REASON_LENGTH)
]


class TrainerMemberSummary(_Strict):
    """One assigned member. Training data only (ADR-0016 §3)."""

    member_id: UUID
    gym_id: UUID
    display_name: DisplayName | None
    membership_status: MembershipStatus
    assigned_at: AwareDatetime
    last_completed_at: AwareDatetime | None
    sessions_last_30_days: int = Field(ge=0)
    open_escalations: int = Field(ge=0)
    plan_status: TrainerPlanStatus


class PlanVersionSummary(_Strict):
    id: UUID
    version: int = Field(gt=0)
    source: PlanSource
    reason: str | None = Field(min_length=1, max_length=REASON_LENGTH)
    created_at: AwareDatetime
    status: PlanStatus


class TrainerExerciseSummary(_Strict):
    """`ExerciseSummary` without the member's free-text note (M5 review)."""

    exercise_id: ExerciseId
    status: Literal["completed", "skipped"]
    skip_reason: SkipReason | None
    prescription: Prescription
    tracked: bool
    sets: list[SummarySet] = Field(max_length=51)
    total_reps: int = Field(ge=0)
    total_duration_s: int = Field(ge=0)
    cues: list[SummaryCue] = Field(max_length=200)
    tracking_degraded: list[SummaryTrackingSpan] = Field(max_length=100)
    perceived_difficulty: Difficulty | None


class TrainerSessionSummary(_Strict):
    """A completed workout as the trainer sees it: `SessionSummary` without any note."""

    session_id: UUID
    started_at: AwareDatetime | None
    completed_at: AwareDatetime | None
    exercises: list[TrainerExerciseSummary] = Field(max_length=50)
    perceived_difficulty: Difficulty | None

    @classmethod
    def of(cls, summary: SessionSummary) -> "TrainerSessionSummary":
        return cls.model_validate(
            summary.model_dump(exclude={"note": True, "exercises": {"__all__": {"note"}}})
        )


class TrainerMemberDetail(_Strict):
    member: TrainerMemberSummary
    current_plan: TrainingPlanOut | None
    plan_versions: list[PlanVersionSummary] = Field(max_length=PLAN_VERSIONS)
    # without the member's notes: those are theirs (M5 review)
    recent_sessions: list[TrainerSessionSummary] = Field(max_length=RECENT_SESSIONS)
    progress: ProgressSummary


class TrainerPlanModificationRequest(_Strict):
    edits: list[PlanEdit] = Field(min_length=EDITS[0], max_length=EDITS[1])
    # shown to the member; never logged or audited
    reason: Reason


# --- Escalations (M5 S4, FR-06, FR-11; ADR-0016 §5) ----------------------------------------------

EscalationReason = Literal[
    "plan_too_hard", "plan_too_easy", "pain_or_discomfort", "technique_question", "other"
]
ESCALATION_REASONS: tuple[EscalationReason, ...] = get_args(EscalationReason)
EscalationResolution = Literal["plan_changed", "advice_given", "no_change_needed", "referred_out"]
# the reason that makes the app show its fixed "stop and see a professional" notice
SAFETY_REASON = "pain_or_discomfort"


class MemberEscalationRequest(_Strict):
    reason_code: EscalationReason
    note: Note | None = None
    # needed only when the member has trainers in several gyms
    gym_id: UUID | None = None


class TrainerEscalationRequest(_Strict):
    member_id: UUID
    reason_code: EscalationReason
    note: Note | None = None


class EscalationResolveRequest(_Strict):
    resolution_code: EscalationResolution
    note: Note | None = None


class MemberEscalationView(_Strict):
    """An escalation as the member sees it: codes, dates and the trainer's resolution note (their
    answer to the member). Never the member's own note or who resolved it."""

    id: UUID
    gym_id: UUID
    source: EscalationSource
    reason_code: Code
    status: EscalationStatus
    created_at: AwareDatetime
    resolution_code: Code | None
    resolution_note: Note | None
    resolved_at: AwareDatetime | None
    # pain or discomfort: the web shows its fixed safety line (the API carries only the flag)
    safety_notice: bool
