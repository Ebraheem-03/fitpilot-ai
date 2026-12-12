"""Synthetic contexts and turns for coaching-assistant tests (FR-09). No real people, no network."""

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from app.schemas.plan import TrainingPlan
from app.services.coaching.context import CoachContext, digest_sessions
from app.services.plans.inputs import PlanInputs
from tests.llm_helpers import VALID_PLAN

INPUTS = PlanInputs(
    primary_goal="general_fitness",
    experience_level="beginner",
    days_per_week=3,
    session_minutes=30,
    equipment=(),
)
SESSION_ID = uuid.UUID("11111111-2222-4333-8444-555555555555")
NOTE = "secret note about my left knee"


def summary(session_id: uuid.UUID = SESSION_ID, *, cue: bool = True) -> dict[str, Any]:
    """A stored SessionSummary: squat tracked with one depth cue, plank logged, a note."""
    cues = (
        [
            {
                "rule_id": "squat.depth.shallow",
                "ruleset_version": 4,
                "message_id": "squat_depth_shallow_v1",
                "shown_at": "2026-12-10T18:05:00+00:00",
                "measurements": {"min_knee_angle_deg": 131.0},
                "response": None,
            }
        ]
        if cue
        else []
    )
    return {
        "session_id": str(session_id),
        "started_at": "2026-12-10T18:00:00+00:00",
        "completed_at": "2026-12-10T18:30:00+00:00",
        "exercises": [
            {
                "exercise_id": "bodyweight_squat",
                "status": "completed",
                "skip_reason": None,
                "prescription": "reps",
                "tracked": True,
                "sets": [
                    {
                        "set_index": 0,
                        "source": "tracked",
                        "reps": 10,
                        "duration_s": None,
                        "perceived_difficulty": 6,
                    }
                ],
                "total_reps": 10,
                "total_duration_s": 0,
                "cues": cues,
                "tracking_degraded": [],
                "perceived_difficulty": 6,
                "note": NOTE,
            },
            {
                "exercise_id": "plank",
                "status": "skipped",
                "skip_reason": "no_time",
                "prescription": "duration",
                "tracked": False,
                "sets": [],
                "total_reps": 0,
                "total_duration_s": 0,
                "cues": [],
                "tracking_degraded": [],
                "perceived_difficulty": None,
                "note": None,
            },
        ],
        "perceived_difficulty": 6,
        "note": NOTE,
    }


def context(*, plan: bool = True, sessions: int = 1, pending: bool = False) -> CoachContext:
    digests, cues = digest_sessions(
        [(SESSION_ID, datetime(2026, 12, 10, 18, 30, tzinfo=UTC), summary())][:sessions]
    )
    return CoachContext(
        inputs=INPUTS,
        plan=TrainingPlan.model_validate(VALID_PLAN) if plan else None,
        plan_version=1 if plan else None,
        pending_proposal_version=2 if pending else None,
        sessions=digests,
        cues=cues,
    )


SWAP_EDIT: dict[str, Any] = {
    "kind": "swap",
    "day_of_week": "monday",
    "exercise_id": "bodyweight_squat",
    "new_exercise_id": "reverse_lunge",
    "sets": None,
    "reps": None,
    "duration_s": None,
    "rest_s": None,
    "progression": None,
}


def turn(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "intent": "answer",
        "reply": "Monday is a full-body day: Bodyweight Squat, Glute Bridge and Plank.",
        "references": {
            "exercise_ids": ["bodyweight_squat", "glute_bridge", "plank"],
            "rule_ids": [],
            "session_refs": [],
        },
        "plan_change": None,
    }
    out = copy.deepcopy(base)
    out.update(changes)
    return out


def proposal_turn(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "intent": "propose_plan_change",
        "reply": "On Monday, Reverse Lunge could replace Bodyweight Squat for some variety.",
        "references": {
            "exercise_ids": ["bodyweight_squat", "reverse_lunge"],
            "rule_ids": [],
            "session_refs": [],
        },
        "plan_change": {"edits": [copy.deepcopy(SWAP_EDIT)], "reason": "More variety on Monday."},
    }
    return turn(**{**fields, **changes})
