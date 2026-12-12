"""The pydantic plan models must match the zod contract exported to JSON Schema (FR-02, blueprint
§12), and enforce the same invariants as packages/exercise-contracts/test/training-plan.test.ts."""

import copy
import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.plan import (
    DAYS_OF_WEEK,
    PLAN_SOURCES,
    DayOfWeek,
    PlanEdit,
    PlanIssueCode,
    PlanModificationRequest,
    PlanSource,
    PlanStatus,
    TrainingPlan,
    TrainingPlanOut,
)
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


def test_training_plan_matches() -> None:
    mirror = TypeAdapter(TrainingPlan).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod("training-plan.schema.json"))


def test_training_plan_resource_matches() -> None:
    mirror = TypeAdapter(TrainingPlanOut).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod("training-plan-resource.schema.json"))


def test_plan_modification_request_matches() -> None:
    mirror = TypeAdapter(PlanModificationRequest).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod("plan-modification-request.schema.json"))


def test_sources_and_statuses_match() -> None:
    zod = _zod("training-plan-resource.schema.json")["properties"]
    assert zod["source"]["enum"] == list(get_args(PlanSource)) == list(PLAN_SOURCES)
    assert zod["status"]["enum"] == list(get_args(PlanStatus))


def test_days_tuple_matches_the_literal() -> None:
    assert DAYS_OF_WEEK == get_args(DayOfWeek)


def test_issue_codes_match() -> None:
    zod = _zod("training-plan-resource.schema.json")
    codes = zod["properties"]["validation_issues"]["items"]["properties"]["code"]["enum"]
    assert codes == list(get_args(PlanIssueCode))


SQUAT = {
    "exercise_id": "bodyweight_squat",
    "sets": 3,
    "reps": 10,
    "duration_s": None,
    "rest_s": 60,
    "progression": "Add two reps a week until 15.",
}
PLANK = {**SQUAT, "exercise_id": "plank", "reps": None, "duration_s": 30}
PLAN: dict[str, Any] = {
    "days": [
        {"day_of_week": "monday", "focus": "Full body", "exercises": [SQUAT, PLANK]},
        {"day_of_week": "thursday", "focus": "Full body", "exercises": [SQUAT]},
    ],
    "rationale": "Two full-body days suit a beginner with no equipment.",
}


def _plan() -> dict[str, Any]:
    return copy.deepcopy(PLAN)


def _error_types(data: dict[str, Any]) -> list[str]:
    try:
        TrainingPlan.model_validate(data)
    except ValidationError as e:
        return [err["type"] for err in e.errors()]
    return []


def test_accepts_a_valid_plan() -> None:
    assert _error_types(_plan()) == []


@pytest.mark.parametrize("change", [{"duration_s": 30}, {"reps": None}])
def test_exactly_one_of_reps_or_duration(change: dict[str, Any]) -> None:
    plan = _plan()
    plan["days"][0]["exercises"][0] = {**SQUAT, **change}
    assert _error_types(plan) == ["reps_or_duration"]


def test_reps_and_duration_must_be_present_not_omitted() -> None:
    plan = _plan()
    plan["days"][0]["exercises"][0] = {k: v for k, v in SQUAT.items() if k != "duration_s"}
    assert _error_types(plan) == ["missing"]


def test_distinct_days_and_no_repeat_within_a_day() -> None:
    same_day = _plan()
    same_day["days"][1]["day_of_week"] = "monday"
    assert _error_types(same_day) == ["days_distinct"]
    twice = _plan()
    twice["days"][1]["exercises"].append(SQUAT)
    assert _error_types(twice) == ["duplicate_exercise"]


def test_bounds_and_closed_objects() -> None:
    plan = _plan()
    plan["days"][0]["exercises"][0] = {**SQUAT, "sets": 7}
    assert _error_types(plan) != []
    assert _error_types({**_plan(), "member_id": "x"}) != []
    assert _error_types({**_plan(), "days": []}) != []


def _resource(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "0b3f6a52-6a0b-4f43-8d4e-5f4a5f6a7b8c",
        "version": 2,
        "status": "active",
        "prompt_version": "plan-v1",
        "model": "openai/gpt-oss-120b",
        "created_at": "2026-10-29T10:00:00.123456+00:00",
        "validation_issues": [],
        "plan": _plan(),
        "source": "generated",
        "reason": None,
        "parent_plan_id": None,
        "changes": [],
        "decided_at": None,
        **overrides,
    }


def test_resource_review_invariants() -> None:
    TrainingPlanOut.model_validate(_resource())
    TrainingPlanOut.model_validate(_resource(status="superseded"))
    issue = [{"code": "equipment", "message": "monday: dumbbell_row needs dumbbells"}]
    TrainingPlanOut.model_validate(
        _resource(status="needs_review", plan=None, validation_issues=issue)
    )
    with pytest.raises(ValidationError, match="plan must be null"):
        TrainingPlanOut.model_validate(_resource(status="needs_review", validation_issues=issue))
    with pytest.raises(ValidationError, match="validation_issues must be non-empty"):
        TrainingPlanOut.model_validate(_resource(status="needs_review", plan=None))
    with pytest.raises(ValidationError, match="plan must be null"):
        TrainingPlanOut.model_validate(_resource(plan=None))
    with pytest.raises(ValidationError):
        TrainingPlanOut.model_validate(_resource(validation_issues=issue))


CHANGE = {
    "kind": "adjust",
    "day_of_week": "monday",
    "before": SQUAT,
    "after": {**SQUAT, "sets": 4},
}


def test_resource_changes_are_empty_exactly_when_generated() -> None:
    proposal = {
        "status": "proposed",
        "source": "adjustment_rule",
        "reason": "All sets completed twice in a row.",
        "parent_plan_id": "1b3f6a52-6a0b-4f43-8d4e-5f4a5f6a7b8c",
        "changes": [CHANGE],
    }
    TrainingPlanOut.model_validate(_resource(**proposal))
    for status in ("declined", "expired", "active"):
        TrainingPlanOut.model_validate(_resource(**{**proposal, "status": status}))
    with pytest.raises(ValidationError, match="changes must be empty exactly when"):
        TrainingPlanOut.model_validate(_resource(**{**proposal, "changes": []}))
    with pytest.raises(ValidationError, match="changes must be empty exactly when"):
        TrainingPlanOut.model_validate(_resource(**{**proposal, "source": "generated"}))
    with pytest.raises(ValidationError):
        TrainingPlanOut.model_validate(_resource(**{**proposal, "source": "somebody"}))


def _edit(**fields: Any) -> dict[str, Any]:
    return {
        "kind": "adjust",
        "day_of_week": "monday",
        "exercise_id": "bodyweight_squat",
        "sets": 4,
        **fields,
    }


def test_edit_defaults_and_shape_rules() -> None:
    edit = PlanEdit.model_validate(_edit())
    assert (edit.reps, edit.duration_s, edit.rest_s, edit.new_exercise_id, edit.progression) == (
        None,
        None,
        None,
        None,
        None,
    )
    swap = {"kind": "swap", "new_exercise_id": "reverse_lunge"}
    PlanEdit.model_validate(_edit(**swap))
    with pytest.raises(ValidationError, match="a swap needs new_exercise_id"):
        PlanEdit.model_validate(_edit(kind="swap"))
    for extra in ({"new_exercise_id": "plank"}, {"progression": "More."}):
        with pytest.raises(ValidationError, match="an adjustment cannot name"):
            PlanEdit.model_validate(_edit(**extra))
    for bad in ({"sets": 7}, {"rest_s": 5}, {"member_id": "x"}, {"exercise_id": "Not A Slug"}):
        with pytest.raises(ValidationError):
            PlanEdit.model_validate(_edit(**bad))


def test_request_bounds_and_defaults() -> None:
    request = PlanModificationRequest.model_validate({"edits": [_edit()]})
    assert (request.reason, request.apply) == (None, False)
    for bad in ({"edits": []}, {"edits": [_edit()] * 9}, {"edits": [_edit()], "reason": "x" * 201}):
        with pytest.raises(ValidationError):
            PlanModificationRequest.model_validate(bad)
