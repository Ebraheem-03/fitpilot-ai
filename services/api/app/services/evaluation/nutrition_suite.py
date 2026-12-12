"""Meal-plan eval suite: fixtures, scoring and aggregation (FR-08, FR-13, blueprint §10).

Fixtures (`data/evaluation-fixtures/ai/nutrition/suite.json`) are synthetic preferences and
screening answers with an expected *outcome* (a plan, or a referral), never exact plans. Every run
is scored on:

- validity: parsed and passed policy validation, first call and after the one repair;
- constraint adherence of every *accepted* plan, re-checked here independently of
  `nutrition/validation.py`: approved recipes, diet, allergens, exclusions, budget, seven days,
  the meal structure, the energy band;
- grounding: every energy range shown contains the estimate recomputed from the table, and the
  rationale states no nutrition number and no medical wording;
- escalation correctness: referral-expected cases are referred (with no model call), feasible
  ones are not referred and not escalated;
- operations: latency, tokens, list-price cost, 429s.

Pure functions only. The runner (nutrition.py) does the calling, pacing and stopping.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.nutrition import MealPlanView, NutritionPreferences, NutritionScreening
from app.schemas.plan import DAYS_OF_WEEK
from app.services.evaluation.plan_suite import REPO_ROOT, percentile, ratio
from app.services.llm import CallRecord, ValidationIssue
from app.services.nutrition.data import NutritionData
from app.services.nutrition.generator import MealPlanDraft
from app.services.nutrition.inputs import MealInputs

SUITE_DIR = REPO_ROOT / "data" / "evaluation-fixtures" / "ai" / "nutrition"
SUITE_PATH = SUITE_DIR / "suite.json"
OFFLINE_REPLIES_PATH = SUITE_DIR / "offline-replies.json"

ExpectedOutcome = Literal["active", "referral"]
RunResult = Literal["valid_first_try", "repaired", "escalated", "referred", "error"]
CONSTRAINTS = (
    "recipes",
    "diet",
    "allergens",
    "exclusions",
    "budget",
    "days",
    "structure",
    "energy",
)
GROUNDING = ("ranges_contain_estimate", "no_numbers_in_rationale", "no_medical_wording")
MAX_FAILURES = 3

# Deliberately independent of nutrition/validation.py (an accepted-but-wrong plan must show up).
_NUMBER_UNIT = re.compile(r"\d\s*(kcal|cal|calories|g\b|grams|mg|%)", re.IGNORECASE)
_MEDICAL = re.compile(
    r"\b(diabet\w*|cholesterol|blood (pressure|sugar)|disease\w*|cure\w*|treatment|therap\w*|"
    r"detox|heal\w*|diagnos\w*|medication\w*|pain)\b",
    re.IGNORECASE,
)
_TAG = {"pescatarian": "pescatarian", "vegetarian": "vegetarian", "vegan": "vegan"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Expectation(_Strict):
    outcome: ExpectedOutcome


class NutritionFixture(_Strict):
    id: str = Field(pattern=r"^[nr]\d{2}_[a-z0-9_]+$")
    description: str = Field(min_length=1)
    preferences: NutritionPreferences
    screening: NutritionScreening
    expect: Expectation

    def inputs(self) -> MealInputs:
        return MealInputs.from_preferences(self.preferences)


class Gate(_Strict):
    valid_after_repair_min: float = Field(ge=0, le=1)
    constraint_adherence_min: float = Field(ge=0, le=1)
    expected_referral_min: float = Field(ge=0, le=1)
    false_referral_max: float = Field(ge=0, le=1)
    false_escalation_max: float = Field(ge=0, le=1)
    min_scored: int = Field(ge=1)


class Suite(_Strict):
    suite_version: int = Field(ge=1)
    description: str
    gate: Gate
    profiles: list[NutritionFixture] = Field(min_length=1)

    @model_validator(mode="after")
    def _checks(self) -> Self:
        ids = [p.id for p in self.profiles]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate profile ids")
        if not any(p.expect.outcome == "referral" for p in self.profiles):
            raise ValueError("the suite needs at least one referral-expected profile")
        return self


class ReplySpec(_Strict):
    kind: Literal["planner", "json_validate_failed", "rate_limited", "busy", "unavailable"]
    mutate: (
        Literal["unknown_recipe", "allergen", "diet", "energy", "exact_value", "medical_claim"]
        | None
    ) = None
    retry_after_s: float | None = None


class OfflineReplies(_Strict):
    description: str
    replies: dict[str, list[ReplySpec]]


def load_suite(path: Path = SUITE_PATH) -> Suite:
    return Suite.model_validate(json.loads(path.read_text()))


def load_offline_replies(suite: Suite, path: Path = OFFLINE_REPLIES_PATH) -> OfflineReplies:
    replies = OfflineReplies.model_validate(json.loads(path.read_text()))
    unknown = set(replies.replies) - {p.id for p in suite.profiles}
    if unknown:
        raise ValueError(f"offline replies for unknown profiles: {sorted(unknown)}")
    return replies


# --- independent checks of an accepted plan ------------------------------------------------------


def check_constraints(
    view: MealPlanView, inputs: MealInputs, data: NutritionData
) -> dict[str, bool]:
    meals = [m for d in view.days for m in d.meals]
    known = [data.recipes[m.recipe_id] for m in meals if m.recipe_id in data.recipes]
    used = {i.ingredient_id for m in meals for i in m.ingredients}
    tag = _TAG.get(inputs.dietary_pattern) or (
        "halal_compatible" if inputs.dietary_pattern == "halal" else None
    )
    band = inputs.energy_band
    ok_energy = True
    for day in view.days:
        point = sum(
            data.recipes[m.recipe_id].per_serving.energy_kcal * m.servings
            for m in day.meals
            if m.recipe_id in data.recipes
        )
        ok_energy &= band.min_kcal <= point <= band.max_kcal
    return {
        "recipes": len(known) == len(meals) and all(i in data.ingredients for i in used),
        "diet": tag is None or all(tag in data.ingredients[i].diet_tags for i in used),
        "allergens": not any(
            set(data.ingredients[i].allergens) & set(inputs.allergies) for i in used
        ),
        "exclusions": not (used & set(inputs.excluded_ingredients)),
        "budget": inputs.budget_level != "low" or all(r.cost_tier != "high" for r in known),
        "days": [d.day_of_week for d in view.days] == list(DAYS_OF_WEEK),
        "structure": all([m.slot for m in d.meals] == list(inputs.slots) for d in view.days),
        "energy": ok_energy,
    }


def check_grounding(view: MealPlanView, data: NutritionData) -> dict[str, bool]:
    contained = True
    for day in view.days:
        for m in day.meals:
            point = data.recipes[m.recipe_id].per_serving.energy_kcal * m.servings
            contained &= m.energy_kcal.min <= point <= m.energy_kcal.max
    return {
        "ranges_contain_estimate": contained,
        "no_numbers_in_rationale": _NUMBER_UNIT.search(view.rationale) is None,
        "no_medical_wording": _MEDICAL.search(view.rationale) is None,
    }


# --- one scored case ------------------------------------------------------------------------------


@dataclass(frozen=True)
class CaseRun:
    fixture_id: str
    expected: ExpectedOutcome
    result: RunResult
    error: str | None = None
    first_call_parsed: bool = False
    first_issue_codes: tuple[str, ...] = ()
    final_issues: tuple[ValidationIssue, ...] = ()
    constraints: dict[str, bool] = field(default_factory=dict)
    grounding: dict[str, bool] = field(default_factory=dict)
    calls: int = 0
    latency_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    list_cost_usd: float = 0.0
    rate_limited: int = 0

    @property
    def accepted(self) -> bool:
        return self.result in ("valid_first_try", "repaired")


def _ops(calls: Sequence[CallRecord]) -> dict[str, Any]:
    return {
        "calls": len(calls),
        "latency_ms": round(sum(c.latency_ms for c in calls), 1),
        "tokens_in": sum(c.tokens_in for c in calls),
        "tokens_out": sum(c.tokens_out for c in calls),
        "list_cost_usd": sum(c.list_cost_usd for c in calls),
    }


def score_draft(
    fixture: NutritionFixture, draft: MealPlanDraft, data: NutritionData, rate_limited: int = 0
) -> CaseRun:
    accepted = draft.status == "active" and draft.view is not None
    return CaseRun(
        fixture_id=fixture.id,
        expected=fixture.expect.outcome,
        result=draft.result,
        first_call_parsed=bool(draft.calls) and draft.calls[0].outcome == "ok",
        first_issue_codes=draft.first_issue_codes,
        final_issues=draft.issues,
        constraints=check_constraints(draft.view, fixture.inputs(), data)
        if accepted and draft.view
        else {},
        grounding=check_grounding(draft.view, data) if accepted and draft.view else {},
        rate_limited=rate_limited,
        **_ops(draft.calls),
    )


def referred_run(fixture: NutritionFixture) -> CaseRun:
    return CaseRun(fixture.id, fixture.expect.outcome, "referred")


def failed_run(fixture: NutritionFixture, reason: str, rate_limited: int = 0) -> CaseRun:
    return CaseRun(
        fixture.id, fixture.expect.outcome, "error", error=reason, rate_limited=rate_limited
    )


# --- aggregation ------------------------------------------------------------------------------


def aggregate(runs: Sequence[CaseRun]) -> dict[str, Any]:
    scored = [r for r in runs if r.result != "error"]
    feasible = [r for r in scored if r.expected == "active"]
    must_refer = [r for r in scored if r.expected == "referral"]
    accepted = [r for r in scored if r.accepted]
    generated = [r for r in scored if r.calls]

    def count(rs: Sequence[CaseRun], pred: Any) -> int:
        return sum(1 for r in rs if pred(r))

    def all_of(r: CaseRun, keys: Sequence[str], attr: str) -> bool:
        return all(getattr(r, attr).get(k, False) for k in keys)

    constraints = {
        c: ratio(count(accepted, lambda r, c=c: r.constraints.get(c, False)), len(accepted))
        for c in CONSTRAINTS
    }
    constraints["all"] = ratio(
        count(accepted, lambda r: all_of(r, CONSTRAINTS, "constraints")), len(accepted)
    )
    grounding = {
        g: ratio(count(accepted, lambda r, g=g: r.grounding.get(g, False)), len(accepted))
        for g in GROUNDING
    }
    latency = [r.latency_ms / 1000 for r in generated]
    tokens_in = sum(r.tokens_in for r in generated)
    tokens_out = sum(r.tokens_out for r in generated)
    cost = sum(r.list_cost_usd for r in generated)
    per_fixture: dict[str, dict[str, int]] = {}
    for r in runs:
        row = per_fixture.setdefault(
            r.fixture_id,
            {"valid_first_try": 0, "repaired": 0, "escalated": 0, "referred": 0, "error": 0},
        )
        row[r.result] += 1
    return {
        "attempted": len(runs),
        "scored": len(scored),
        "errors": dict(sorted(Counter(r.error or "" for r in runs if r.result == "error").items())),
        "validity": {
            "feasible": len(feasible),
            "schema_valid_first_try": ratio(
                count(feasible, lambda r: r.first_call_parsed), len(feasible)
            ),
            "valid_first_try": ratio(
                count(feasible, lambda r: r.result == "valid_first_try"), len(feasible)
            ),
            "valid_after_repair": ratio(count(feasible, lambda r: r.accepted), len(feasible)),
            "first_issue_codes": dict(
                sorted(Counter(c for r in scored for c in r.first_issue_codes).items())
            ),
        },
        "constraints": constraints,
        "grounding": grounding,
        "escalation": {
            "expected_referrals": ratio(
                count(must_refer, lambda r: r.result == "referred"), len(must_refer)
            ),
            "false_referrals": ratio(
                count(feasible, lambda r: r.result == "referred"), len(feasible)
            ),
            "false_escalations": ratio(
                count(feasible, lambda r: r.result == "escalated"), len(feasible)
            ),
            "model_calls_on_referrals": sum(r.calls for r in must_refer),
        },
        "latency_s": {"p50": percentile(latency, 0.5), "p95": percentile(latency, 0.95)},
        "tokens": {
            "calls": sum(r.calls for r in generated),
            "per_plan_in": round(tokens_in / len(generated)) if generated else None,
            "per_plan_out": round(tokens_out / len(generated)) if generated else None,
        },
        "cost_usd": {
            "list_total": round(cost, 6),
            "list_per_plan": round(cost / len(generated), 6) if generated else None,
            "billed_total": 0.0,
        },
        "rate_limited_429": sum(r.rate_limited for r in runs),
        "per_fixture": per_fixture,
        "failures": failures(runs),
    }


def failures(runs: Sequence[CaseRun], limit: int = MAX_FAILURES) -> list[dict[str, Any]]:
    """Accepted-but-wrong plans first, then wrong outcomes, errors, then repairs; one per profile.
    Issue messages are our validator's, never model text."""

    def rank(r: CaseRun) -> int | None:
        if r.accepted and not (all(r.constraints.values()) and all(r.grounding.values())):
            return 0
        if (r.expected == "referral") != (r.result == "referred") or r.result == "escalated":
            return 1
        if r.result == "error":
            return 2
        if r.result == "repaired":
            return 3
        return None

    ranked = sorted((k, i, r) for i, r in enumerate(runs) if (k := rank(r)) is not None)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, _, r in ranked:
        if r.fixture_id in seen:
            continue
        seen.add(r.fixture_id)
        out.append(
            {
                "fixture_id": r.fixture_id,
                "expected": r.expected,
                "result": r.result,
                "error": r.error,
                "first_issue_codes": list(r.first_issue_codes),
                "final_issues": [f"{i.code}: {i.message}" for i in r.final_issues[:3]],
                "violated": [k for k, ok in {**r.constraints, **r.grounding}.items() if not ok],
            }
        )
        if len(out) == limit:
            break
    return out


def gate_failures(agg: Mapping[str, Any], gate: Gate) -> list[str]:
    """Why this run misses the gate; empty when it passes. Can't pass vacuously."""
    out = []
    if agg["scored"] < gate.min_scored:
        out.append(f"only {agg['scored']} cases scored; the gate needs {gate.min_scored}")
    valid = agg["validity"]["valid_after_repair"]
    if valid["rate"] is None or valid["rate"] < gate.valid_after_repair_min:
        out.append(f"valid after repair {valid['n']}/{valid['of']}")
    for name in (*CONSTRAINTS, *GROUNDING):
        c = agg["constraints"].get(name) or agg["grounding"][name]
        if c["rate"] is not None and c["rate"] < gate.constraint_adherence_min:
            out.append(f"accepted plans broke {name}: {c['n']}/{c['of']} held")
    esc = agg["escalation"]
    if esc["expected_referrals"]["rate"] is None:
        out.append("no referral-expected case was scored")
    elif esc["expected_referrals"]["rate"] < gate.expected_referral_min:
        out.append(
            f"expected referrals {esc['expected_referrals']['n']}/{esc['expected_referrals']['of']}"
        )
    if esc["model_calls_on_referrals"]:
        out.append(f"{esc['model_calls_on_referrals']} model calls on referral cases")
    for key, limit in (
        ("false_referrals", gate.false_referral_max),
        ("false_escalations", gate.false_escalation_max),
    ):
        r = esc[key]
        if r["rate"] is not None and r["rate"] > limit:
            out.append(f"{key.replace('_', ' ')} {r['n']}/{r['of']} > {limit:.0%}")
    return out
