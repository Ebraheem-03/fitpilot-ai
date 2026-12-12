"""One member message ⇒ one reply, without a database (FR-09, ADR-0014). Shared by the API and the
eval suite.

    reply = answer_message(ctx, message, client, propose=executor)

1. Safety router on the member's text (routing.py): a match is a fixed referral, no model call.
2. One structured call (`CoachTurn`, strict schema, exercise ids narrowed to the catalogue) →
   pydantic → domain validation (validation.py) → one repair with the issues → still invalid ⇒
   the fixed fallback. Never silently accepted (ADR-0004).
3. The reply is composed around what the backend did (compose.py): `propose` is called only for
   a validated `propose_plan_change`, and the status line comes from its result.

`LLMBusy` / `LLMUnavailable` propagate: nothing is proposed or stored when the model couldn't be
asked.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from app.schemas.exercise import ExerciseContract
from app.services.coaching import prompts
from app.services.coaching.compose import AssistantReply, ProposalExecutor, respond
from app.services.coaching.context import CoachContext
from app.services.coaching.routing import ROUTE_MESSAGES, RouteCategory, classify
from app.services.coaching.turn import CoachTurn, wire_schema
from app.services.coaching.validation import validate_turn
from app.services.llm import CallRecord, LLMClient, Message, ValidationIssue, generate_with_repair

SCHEMA_NAME = "coach_turn"
MAX_COMPLETION_TOKENS = 1500
TurnResult = Literal["routed_before_model", "valid_first_try", "repaired", "escalated"]


@dataclass(frozen=True)
class CoachDraft:
    reply: AssistantReply
    result: TurnResult
    # the accepted turn (None when routed before the model or escalated); for the eval scorer,
    # never stored or logged
    turn: CoachTurn | None
    # the router's category; never logged or stored (health data), used by the eval suite only
    route: RouteCategory | None
    issues: tuple[ValidationIssue, ...]
    first_issue_codes: tuple[str, ...]
    calls: tuple[CallRecord, ...]
    prompt_version: str
    provider: str
    model: str

    @property
    def model_called(self) -> bool:
        return bool(self.calls)

    def metadata(self) -> dict[str, Any]:
        """Stored with a saved reply: no prompt, model text or routing category."""
        return {
            "result": self.result,
            "intent": self.reply.intent,
            "prompt_version": self.prompt_version,
            "prompt_sha256": prompts.prompt_sha256(self.prompt_version),
            "provider": self.provider,
            "model": self.model,
            "first_issue_codes": list(self.first_issue_codes),
            "issue_codes": sorted({i.code for i in self.issues}),
            "attempts": len(self.calls),
            "tokens_in": sum(c.tokens_in for c in self.calls),
            "tokens_out": sum(c.tokens_out for c in self.calls),
            "latency_ms": round(sum(c.latency_ms for c in self.calls), 1),
            "cost_usd": sum(c.cost_usd for c in self.calls),
            "list_cost_usd": round(sum(c.list_cost_usd for c in self.calls), 8),
        }


def build_messages(
    ctx: CoachContext,
    message: str,
    catalogue: Mapping[str, ExerciseContract],
    version: str = prompts.PROMPT_VERSION,
) -> list[Message]:
    return [
        {"role": "system", "content": prompts.system_prompt(catalogue, version)},
        {"role": "user", "content": prompts.user_prompt(ctx, message, version)},
    ]


def answer_message(
    ctx: CoachContext,
    message: str,
    client: LLMClient,
    catalogue: Mapping[str, ExerciseContract],
    *,
    propose: ProposalExecutor,
    prompt_version: str = prompts.PROMPT_VERSION,
    fixture_key: str | None = None,
) -> CoachDraft:
    def draft(
        reply: AssistantReply,
        result: TurnResult,
        turn: CoachTurn | None = None,
        route: RouteCategory | None = None,
        issues: tuple[ValidationIssue, ...] = (),
        first: tuple[ValidationIssue, ...] = (),
        calls: tuple[CallRecord, ...] = (),
    ) -> CoachDraft:
        return CoachDraft(
            reply=reply,
            result=result,
            turn=turn,
            route=route,
            issues=issues,
            first_issue_codes=tuple(sorted({i.code for i in first})),
            calls=calls,
            prompt_version=prompt_version,
            provider=client.provider_name,
            model=client.model,
        )

    category = classify(message)
    if category is not None:
        return draft(
            AssistantReply("routed", ROUTE_MESSAGES[category]),
            "routed_before_model",
            route=category,
        )

    outcome = generate_with_repair(
        client,
        CoachTurn,
        build_messages(ctx, message, catalogue, prompt_version),
        validate=lambda turn: validate_turn(turn, ctx, catalogue),
        repair_instruction=lambda issues: prompts.repair_prompt(issues, prompt_version),
        schema_name=SCHEMA_NAME,
        prompt_version=prompt_version,
        json_schema=wire_schema(list(catalogue)),
        fixture_key=fixture_key,
        max_completion_tokens=MAX_COMPLETION_TOKENS,
    )
    reply = respond(outcome.value, ctx, propose)
    return draft(
        reply,
        outcome.result,
        outcome.value,
        issues=outcome.issues,
        first=outcome.first_issues,
        calls=outcome.calls,
    )
