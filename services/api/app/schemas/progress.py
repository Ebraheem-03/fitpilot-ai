"""Progress and rule-based adjustments (FR-10, M4 S6). Mirror of
packages/exercise-contracts/src/progress.ts; the zod schemas are the source of truth and
tests/test_progress_contract_parity.py fails when the two drift.

Everything here describes RECORDED activity (sessions, sets, reps, seconds, cue counts, the
difficulty the member reported). Nothing states or implies a change in strength, fitness or the
body (FR-10).
"""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.plan import DayOfWeek, ExerciseId, PlannedExercise
from app.schemas.session import RuleId

# PROGRESS_LIMITS in progress.ts
WEEKS = (1, 26)
DEFAULT_WEEKS = 8
POINTS_PER_EXERCISE = 60
MAX_EXERCISES = 50
MAX_SUGGESTIONS = 8
SESSIONS_CITED = 2

Count = Annotated[int, Field(ge=0)]
Difficulty = Annotated[int, Field(ge=1, le=10)]

AdjustmentRuleId = Literal["progress.two_full_sessions", "ease.two_hard_sessions"]
ADJUSTMENT_RULES: tuple[AdjustmentRuleId, ...] = (
    "progress.two_full_sessions",
    "ease.two_hard_sessions",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProgressPoint(_Strict):
    """One recorded exercise in one completed session."""

    session_id: UUID
    completed_at: AwareDatetime
    skipped: bool
    # at least one set was counted by the camera
    tracked: bool
    set_count: Count
    total_reps: Count
    total_duration_s: Count
    cue_count: Count
    # what the member reported for the exercise (their last rated set); null when not rated
    perceived_difficulty: Difficulty | None


class ExerciseProgress(_Strict):
    exercise_id: ExerciseId
    sessions_done: Count
    sessions_skipped: Count
    total_sets: Count
    total_reps: Count
    total_duration_s: Count
    cue_count: Count
    # {rule_id: times shown}: cues the member was shown, each from a versioned rule (FR-06)
    cue_counts: dict[RuleId, Count]
    # oldest first; the latest POINTS_PER_EXERCISE
    points: list[ProgressPoint] = Field(max_length=POINTS_PER_EXERCISE)


class ProgressWeek(_Strict):
    """Sessions completed in one week (Monday to Sunday, UTC)."""

    week_start: date
    sessions_completed: Count


class Consistency(_Strict):
    sessions_completed: Count
    # distinct days (UTC) with a completed session
    active_days: Count
    # days in the member's current plan; null when they have none
    target_days_per_week: Count | None
    # weeks (of those listed) with at least that many completed sessions; null without a plan
    weeks_at_target: Count | None
    # oldest first, one entry per week in the window, empty weeks included
    weeks_detail: list[ProgressWeek] = Field(max_length=WEEKS[1])


class Completion(_Strict):
    sessions_started: Count
    sessions_completed: Count
    exercises_recorded: Count
    exercises_skipped: Count


class ProgressSummary(_Strict):
    weeks: Annotated[int, Field(ge=WEEKS[0], le=WEEKS[1])]
    since: AwareDatetime
    until: AwareDatetime
    consistency: Consistency
    completion: Completion
    # exercises with at least one recorded or skipped entry, most recent first
    exercises: list[ExerciseProgress] = Field(max_length=MAX_EXERCISES)


# --- Rule-based adjustments -----------------------------------------------------------------


class CitedSession(_Strict):
    """A session a rule used, as recorded."""

    session_id: UUID
    completed_at: AwareDatetime
    sets_recorded: Count
    total_reps: Count
    total_duration_s: Count
    perceived_difficulty: Difficulty | None


class AdjustmentCitation(_Strict):
    """Which rule fired for which exercise, and the sessions it was based on (newest first)."""

    rule_id: AdjustmentRuleId
    exercise_id: ExerciseId
    day_of_week: DayOfWeek
    # only sessions that still exist; empty when the member deleted them since
    sessions: list[CitedSession] = Field(max_length=SESSIONS_CITED)


class AdjustmentSuggestion(AdjustmentCitation):
    """A change the rules would propose now. Nothing is changed until the member accepts it."""

    before: PlannedExercise
    after: PlannedExercise
    # plain statement of the recorded activity and the proposed number
    summary: str = Field(min_length=1, max_length=300)


class PendingAdjustments(_Strict):
    plan_id: UUID
    citations: list[AdjustmentCitation] = Field(max_length=MAX_SUGGESTIONS)


class AdjustmentSuggestions(_Strict):
    """GET /progress/adjustments."""

    # the active plan the suggestions are about; null without one
    plan_id: UUID | None
    suggestions: list[AdjustmentSuggestion] = Field(max_length=MAX_SUGGESTIONS)
    # a rule-based proposal already waiting for the member's decision, with what it cites
    pending: PendingAdjustments | None
    # true when another proposal (any source) is waiting: a new one can't be made until decided
    blocked: bool
