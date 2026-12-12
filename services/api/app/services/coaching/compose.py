"""What the member sees, composed by the server around what the backend did (ADR-0014 §10).

The model's reply is used only for `answer` and, as the explanation, for a proposal the backend
actually saved. Every other outcome is fixed text. The status line after a proposal comes from
the backend's result (version, "your plan has not changed"), never from the model: the assistant
can't claim a change happened that the member hasn't confirmed (FR-09).

Pure: the service (DB) and the eval suite (no DB) share it.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.schemas.coach import (
    CITED_CUES,
    CitedCue,
    CoachOutcome,
    CoachProposal,
    CoachProposalError,
    CoachProposalErrorCode,
)
from app.schemas.plan import PlanEdit, PlanStatus, PlanValidationIssue
from app.services.coaching.context import CoachContext
from app.services.coaching.routing import MODEL_HIGH_RISK
from app.services.coaching.turn import CoachTurn

UNSUPPORTED = (
    "I can help with your training plan, your saved workouts and the exercises in the approved "
    "library. I can't help with that one."
)
FALLBACK = (
    "I couldn't put together a reliable answer to that, so I'm not giving one. Nothing was "
    "changed. You can ask another way, or look at your plan and workout history directly."
)
PROPOSAL_SAVED = (
    "I've saved this as a proposal (version {version}). Your plan has not changed: it changes "
    "only if you accept the proposal on your plan page."
)
PROPOSAL_REPLAYED = (
    "This proposal (version {version}) was already saved. Your plan changes only if you accept "
    "it on your plan page."
)
PROPOSAL_REFUSED: dict[CoachProposalErrorCode, str] = {
    "proposal_pending": (
        "I can't propose that yet: another change is already waiting for your decision. Accept "
        "or decline it on your plan page first. Your plan has not changed."
    ),
    "plan_change_invalid": (
        "I couldn't propose that change because it would break a rule of your plan. Your plan "
        "has not changed."
    ),
    "modification_limit_reached": (
        "You've reached today's limit for plan changes, so I couldn't propose this one. Try again "
        "later. Your plan has not changed."
    ),
    "no_active_plan": (
        "You don't have an active plan to change yet. Generate one on your plan page first. "
        "Nothing was changed."
    ),
    "proposal_failed": (
        "I couldn't make that proposal, so nothing was proposed. Your plan has not changed."
    ),
}


@dataclass(frozen=True)
class ProposalMade:
    plan_id: uuid.UUID
    version: int
    status: PlanStatus
    replayed: bool = False


@dataclass(frozen=True)
class ProposalRefused:
    code: CoachProposalErrorCode
    issues: tuple[PlanValidationIssue, ...] = ()


ProposalResult = ProposalMade | ProposalRefused
# (edits, reason) ⇒ what the backend did. The API passes S5's propose_modification (apply=False);
# the eval suite passes a simulation with S5's pure checks.
ProposalExecutor = Callable[[Sequence[PlanEdit], str], ProposalResult]


@dataclass(frozen=True)
class AssistantReply:
    outcome: CoachOutcome
    content: str
    cited_cues: tuple[CitedCue, ...] = ()
    proposal: CoachProposal | None = None
    proposal_error: CoachProposalError | None = None
    # what the model asked for, for telemetry and evals (never shown, never stored as text)
    intent: Literal["answer", "propose_plan_change", "high_risk", "unsupported", "none"] = "none"
    executed: bool = field(default=False)


def cited_cues(turn: CoachTurn, ctx: CoachContext) -> tuple[CitedCue, ...]:
    """The recorded cues the reply referenced, from the stored events (never the model)."""
    out: list[CitedCue] = []
    for rule_id in dict.fromkeys(turn.references.rule_ids):
        cue = ctx.cues.get(rule_id)
        if cue is None:
            continue  # validation rejects this; belt and braces
        out.append(
            CitedCue(
                rule_id=cue.rule_id,
                message_id=cue.message_id,
                exercise_id=cue.exercise_id,
                session_id=cue.session_id,
                times_shown=cue.times_shown,
                last_measurements=dict(cue.last_measurements),
            )
        )
    return tuple(out[:CITED_CUES])


def fallback() -> AssistantReply:
    return AssistantReply("fallback", FALLBACK)


def respond(turn: CoachTurn | None, ctx: CoachContext, propose: ProposalExecutor) -> AssistantReply:
    """The reply for a validated turn (None: escalated after one repair)."""
    if turn is None:
        return fallback()
    if turn.intent == "high_risk":
        return AssistantReply("routed", MODEL_HIGH_RISK, intent="high_risk")
    if turn.intent == "unsupported":
        return AssistantReply("unsupported", UNSUPPORTED, intent="unsupported")
    cues = cited_cues(turn, ctx)
    if turn.intent == "answer":
        return AssistantReply("answer", turn.reply, cues, intent="answer")

    change = turn.plan_change
    assert change is not None  # validation guarantees it
    result = propose(change.edits, change.reason)
    if isinstance(result, ProposalRefused):
        return AssistantReply(
            "proposal_not_made",
            PROPOSAL_REFUSED[result.code],
            proposal_error=CoachProposalError(code=result.code, issues=list(result.issues)),
            intent="propose_plan_change",
            executed=True,
        )
    status = (PROPOSAL_REPLAYED if result.replayed else PROPOSAL_SAVED).format(
        version=result.version
    )
    return AssistantReply(
        "proposal",
        f"{turn.reply}\n\n{status}",
        cues,
        proposal=CoachProposal(
            plan_id=result.plan_id, version=result.version, status=result.status
        ),
        intent="propose_plan_change",
        executed=True,
    )
