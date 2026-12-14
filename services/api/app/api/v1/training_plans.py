"""/training-plans (FR-02, blueprint §7). Thin: parse, call the service, map domain errors to HTTP.

Error bodies are `{"detail": {"code": ..., "message": ...}}`; the code is what clients branch on:
`profile_required` (409), `generation_in_progress` (409), `plan_limit_reached` (429 + Retry-After),
`coach_busy` (503 + Retry-After), `ai_unavailable` (503), `plan_not_found` (404).

Plan changes (M4 S5): `plan_change_invalid` (422, with `issues`), `proposal_pending` (409, with
`proposal_id`), `proposal_not_pending` (409), `idempotency_key_reused` (409),
`modification_limit_reached` (429 + Retry-After).
"""

import math
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.core.config import Settings, get_settings
from app.models import PlanSource
from app.schemas.plan import PlanModificationRequest, TrainingPlanOut
from app.schemas.workout_session import IDEMPOTENCY_KEY_PATTERN
from app.services.llm import LLMBusy, LLMClient, LLMUnavailable, get_llm_client
from app.services.plans import modification
from app.services.plans import service as plans

# The largest valid request is 8 edits with a 200-character progression and reason each, which is
# about 12 KB with every character written as a six-byte unicode escape. Anything larger is
# refused before parsing.
MAX_BODY_BYTES = 16 * 1024
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))

LLM = Annotated[LLMClient, Depends(get_llm_client)]
# Required: plan generation is the expensive, retried-by-clients call (blueprint §7).
IdempotencyKeyHeader = Annotated[
    str, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)
]
# When the provider gives no retry-after on a busy reply.
DEFAULT_BUSY_RETRY_S = 60
IN_PROGRESS_RETRY_S = 5


def _error(
    status_code: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
    **extra: Any,
) -> HTTPException:
    return HTTPException(
        status_code, detail={"code": code, "message": message, **extra}, headers=headers
    )


def _not_found() -> HTTPException:
    return _error(status.HTTP_404_NOT_FOUND, "plan_not_found", "Training plan not found")


@router.post(
    "/generate",
    response_model=TrainingPlanOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        202: {"model": TrainingPlanOut, "description": "Saved as needs_review"},
        409: {"description": "profile_required or generation_in_progress"},
        429: {"description": "plan_limit_reached (with Retry-After)"},
        503: {"description": "coach_busy (with Retry-After) or ai_unavailable"},
    },
)
def generate_plan(
    user: CurrentUser,
    db: DbSession,
    llm: LLM,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: IdempotencyKeyHeader,
) -> Any:
    """Generate a new plan version from the caller's profile.

    201: a valid plan, now `active` (the previous active plan is `superseded`).
    202: the generator couldn't produce a valid plan after one repair; saved as `needs_review`
    with its issues, and the current plan stays active.
    200: the same Idempotency-Key was used before; that plan is returned, nothing is generated.
    The original plan is replayed whatever the profile says now: to plan from an updated
    profile, send a new key.
    409 `generation_in_progress`: another generation for this member is running; retry later.
    429 `plan_limit_reached`: PLAN_GENERATIONS_PER_DAY plans already made in the last 24 h; the
    Retry-After header is the seconds until the oldest of them ages out. Replays are exempt.
    """
    try:
        result = plans.generate_for_member(
            db, user, idempotency_key, llm, max_per_day=settings.plan_generations_per_day
        )
    except plans.ProfileRequired as e:
        raise _error(
            status.HTTP_409_CONFLICT, "profile_required", "Create your profile first"
        ) from e
    except plans.GenerationInProgress as e:
        raise _error(
            status.HTTP_409_CONFLICT,
            "generation_in_progress",
            "A plan is already being generated",
            {"Retry-After": str(IN_PROGRESS_RETRY_S)},
        ) from e
    except plans.PlanLimitReached as e:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "plan_limit_reached",
            "You have reached today's limit for new plans. Try again later.",
            {"Retry-After": str(e.retry_after_s)},
        ) from e
    except LLMBusy as e:
        retry = math.ceil(e.retry_after_s) if e.retry_after_s else DEFAULT_BUSY_RETRY_S
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "coach_busy",
            "The coach is busy right now. Try again later.",
            {"Retry-After": str(retry)},
        ) from e
    except LLMUnavailable as e:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "ai_unavailable",
            "Plan generation is unavailable right now.",
        ) from e

    out = plans.to_out(result.plan)
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    elif out.status == "needs_review":
        response.status_code = status.HTTP_202_ACCEPTED
    return out


@router.post(
    "/modifications",
    response_model=TrainingPlanOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "plan_not_found: no active plan to change"},
        409: {"description": "proposal_pending or idempotency_key_reused"},
        422: {"description": "plan_change_invalid, with the validator's issues"},
        429: {"description": "modification_limit_reached (with Retry-After)"},
    },
)
def modify_plan(
    body: PlanModificationRequest,
    user: CurrentUser,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: IdempotencyKeyHeader,
) -> Any:
    """The member changes their active plan: swap an exercise for a catalogue one their equipment
    allows, or change its sets, reps / duration or rest. Edits apply in order.

    The result is validated like a generated plan and saved as a NEW version (history is kept).
    201 with `apply: true`: the version is `active` and the old one `superseded`. 201 with
    `apply: false` (default): the version is `proposed`, a change waiting for `POST /{id}/confirm`
    (or `/decline`); the member's plan is unchanged until then. 422 `plan_change_invalid`: nothing
    was saved; `issues` say why. 200 `Idempotent-Replayed`: the key was used before.
    """
    try:
        result = modification.propose_modification(
            db,
            user,
            edits=body.edits,
            source=PlanSource.member_modification,
            reason=body.reason,
            idempotency_key=idempotency_key,
            apply=body.apply,
            max_per_day=settings.plan_modifications_per_day,
        )
    except (plans.PlanNotFound, plans.ProfileRequired, modification.ModificationError) as e:
        raise _modification_error(e) from e
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    return plans.to_out(result.plan)


@router.get("/proposals", response_model=list[TrainingPlanOut])
def list_proposals(user: CurrentUser, db: DbSession) -> list[TrainingPlanOut]:
    """Changes waiting for the caller's decision (from themselves, a rule or the assistant)."""
    return [plans.to_out(p) for p in plans.pending_proposals(db, user)]


@router.post("/{plan_id}/confirm", response_model=TrainingPlanOut)
def confirm_proposal(
    plan_id: uuid.UUID, user: CurrentUser, db: DbSession, response: Response
) -> Any:
    """Accept a pending proposal: it becomes the active plan, the one it was based on is
    superseded. It is validated again against the profile as it is now (422). A repeat is 200 with
    `Idempotent-Replayed`; a declined or expired proposal is 409 `proposal_not_pending`."""
    try:
        result = modification.confirm_proposal(db, user, plan_id)
    except (plans.PlanNotFound, plans.ProfileRequired, modification.ModificationError) as e:
        raise _modification_error(e) from e
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return plans.to_out(result.plan)


@router.post("/{plan_id}/decline", response_model=TrainingPlanOut)
def decline_proposal(
    plan_id: uuid.UUID, user: CurrentUser, db: DbSession, response: Response
) -> Any:
    """Decline a pending proposal; the plan stays as it is and the proposal stays in the history."""
    try:
        result = modification.decline_proposal(db, user, plan_id)
    except (plans.PlanNotFound, modification.ModificationError) as e:
        raise _modification_error(e) from e
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return plans.to_out(result.plan)


def _modification_error(e: Exception) -> HTTPException:
    if isinstance(e, plans.PlanNotFound):
        return _not_found()
    if isinstance(e, plans.ProfileRequired):
        return _error(status.HTTP_409_CONFLICT, "profile_required", "Create your profile first")
    if isinstance(e, modification.PlanChangeRejected):
        return _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "plan_change_invalid",
            "That change would break a rule of your plan. Nothing was saved.",
            issues=[i.model_dump() for i in e.issues],
        )
    if isinstance(e, modification.ProposalPending):
        return _error(
            status.HTTP_409_CONFLICT,
            "proposal_pending",
            "Decide on the pending change first.",
            proposal_id=str(e.plan_id),
        )
    if isinstance(e, modification.ProposalNotPending):
        return _error(
            status.HTTP_409_CONFLICT,
            "proposal_not_pending",
            "That change is not waiting for a decision any more.",
            status=e.status,
        )
    if isinstance(e, modification.IdempotencyKeyReused):
        return _error(
            status.HTTP_409_CONFLICT,
            "idempotency_key_reused",
            "That Idempotency-Key was already used for something else.",
        )
    if isinstance(e, modification.ModificationLimitReached):
        return _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "modification_limit_reached",
            "You have reached today's limit for plan changes. Try again later.",
            {"Retry-After": str(e.retry_after_s)},
        )
    raise e


@router.get("/current", response_model=TrainingPlanOut)
def current_plan(user: CurrentUser, db: DbSession) -> TrainingPlanOut:
    """The caller's active plan; 404 when there is none yet."""
    try:
        return plans.to_out(plans.get_current(db, user))
    except plans.PlanNotFound as e:
        raise _not_found() from e


@router.get("", response_model=list[TrainingPlanOut])
def list_plans(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[TrainingPlanOut]:
    """Every version the caller has, newest first (FR-02: current plan and previous versions)."""
    return [plans.to_out(p) for p in plans.list_versions(db, user, limit)]


@router.get("/{plan_id}", response_model=TrainingPlanOut)
def get_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession) -> TrainingPlanOut:
    try:
        return plans.to_out(plans.get_own(db, user, plan_id))
    except plans.PlanNotFound as e:
        raise _not_found() from e


# Shared with the progress router (FR-10): its adjustment proposals fail the same ways.
error = _error
modification_error = _modification_error
