"""Meal-plan generation without a database (FR-08): the function the API and the eval suite share.

    draft = generate_meal_plan(inputs, load_nutrition_data(), client)

1. The recipes the member may be offered (diet, allergies, exclusions, budget) are both the
   prompt's table and the wire schema's `recipe_id` enum. Referral (screening, energy bounds,
   slots the recipes can't cover) is decided before this is called (service.py).
2. Generate (strict structured output) → parse into MealPlan → policy validation (validation.py).
3. Invalid ⇒ one repair call with the issues ⇒ still invalid ⇒ `needs_review`. Never silently
   accepted (ADR-0004). A valid plan gets its member-facing view computed from the table.

`LLMBusy` / `LLMUnavailable` propagate: nothing is saved when the model couldn't be asked.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from app.schemas.nutrition import CONTRACT_ISSUE_CODES, MealPlan, MealPlanView
from app.services.llm import (
    CallRecord,
    LLMClient,
    Message,
    ValidationIssue,
    generate_with_repair,
    strict_json_schema,
)
from app.services.nutrition import prompts
from app.services.nutrition.data import NutritionData, RecipeFacts
from app.services.nutrition.inputs import MealInputs
from app.services.nutrition.policy import eligible_recipes
from app.services.nutrition.presentation import build_view
from app.services.nutrition.validation import validate_meal_plan

SCHEMA_NAME = "meal_plan"
DraftResult = Literal["valid_first_try", "repaired", "escalated"]


@dataclass(frozen=True)
class MealPlanDraft:
    status: Literal["active", "needs_review"]
    # the accepted plan, or the last parsed draft that failed validation (kept, never shown)
    plan: MealPlan | None
    # the member-facing view; None unless active
    view: MealPlanView | None
    issues: tuple[ValidationIssue, ...]
    result: DraftResult
    inputs: MealInputs
    prompt_version: str
    provider: str
    model: str
    calls: tuple[CallRecord, ...]
    data_sha256: str
    table_version: int
    eligible_recipes: int
    first_issue_codes: tuple[str, ...] = ()

    def metadata(self) -> dict[str, Any]:
        """Stored as `meal_plans.generation_metadata`: no prompt text, no model text, no
        allergy list (counts only, ADR-0013 §8)."""
        return {
            "result": self.result,
            "provider": self.provider,
            "prompt_sha256": prompts.prompt_sha256(self.prompt_version),
            "data_sha256": self.data_sha256,
            "table_version": self.table_version,
            "eligible_recipes": self.eligible_recipes,
            "inputs": self.inputs.as_metadata(),
            "first_issue_codes": list(self.first_issue_codes),
            "attempts": [c.as_metadata() for c in self.calls],
            "tokens_in": sum(c.tokens_in for c in self.calls),
            "tokens_out": sum(c.tokens_out for c in self.calls),
            "latency_ms": round(sum(c.latency_ms for c in self.calls), 1),
            "cost_usd": sum(c.cost_usd for c in self.calls),
            "list_cost_usd": round(sum(c.list_cost_usd for c in self.calls), 8),
        }


def wire_schema(recipe_ids: list[str]) -> dict[str, Any]:
    """Strict JSON schema for MealPlan with `recipe_id` narrowed to these ids. The time pattern and
    the quarter-servings step are stated in the prompt and enforced by pydantic, not sent: strict
    mode's support for them isn't documented (ADR-0006)."""
    schema = strict_json_schema(MealPlan)
    meal = schema["$defs"]["PlannedMeal"]["properties"]
    meal["recipe_id"] = {"type": "string", "enum": recipe_ids}
    meal["time"].pop("pattern", None)
    meal["servings"].pop("multipleOf", None)
    return schema


def build_messages(
    inputs: MealInputs, recipes: Mapping[str, RecipeFacts], version: str
) -> list[Message]:
    return [
        {"role": "system", "content": prompts.system_prompt(recipes, version)},
        {"role": "user", "content": prompts.user_prompt(inputs, version)},
    ]


def generate_meal_plan(
    inputs: MealInputs,
    data: NutritionData,
    client: LLMClient,
    *,
    prompt_version: str = prompts.PROMPT_VERSION,
    fixture_key: str | None = None,
) -> MealPlanDraft:
    recipes = eligible_recipes(data, inputs)

    def draft(
        plan: MealPlan | None,
        issues: tuple[ValidationIssue, ...],
        result: DraftResult,
        calls: tuple[CallRecord, ...] = (),
        first_issues: tuple[ValidationIssue, ...] = (),
    ) -> MealPlanDraft:
        active = not issues and plan is not None
        return MealPlanDraft(
            status="active" if active else "needs_review",
            plan=plan,
            view=build_view(plan, inputs, data) if active and plan is not None else None,
            issues=issues,
            result=result,
            inputs=inputs,
            prompt_version=prompt_version,
            provider=client.provider_name,
            model=client.model,
            calls=calls,
            data_sha256=data.content_sha256,
            table_version=data.table_version,
            eligible_recipes=len(recipes),
            first_issue_codes=tuple(sorted({i.code for i in first_issues})),
        )

    if not recipes:  # the service refers first; this is the backstop
        issue = ValidationIssue("recipe", "no approved recipe fits the member's preferences")
        return draft(None, (issue,), "escalated")

    outcome = generate_with_repair(
        client,
        MealPlan,
        build_messages(inputs, recipes, prompt_version),
        validate=lambda plan: validate_meal_plan(plan, inputs, data),
        repair_instruction=lambda issues: prompts.repair_prompt(issues, prompt_version),
        schema_name=SCHEMA_NAME,
        prompt_version=prompt_version,
        json_schema=wire_schema(list(recipes)),
        custom_issue_codes=CONTRACT_ISSUE_CODES,
        fixture_key=fixture_key if fixture_key is not None else inputs.fixture_key(),
    )
    if outcome.value is not None:
        return draft(outcome.value, (), outcome.result, outcome.calls, outcome.first_issues)
    return draft(outcome.draft, outcome.issues, outcome.result, outcome.calls, outcome.first_issues)
