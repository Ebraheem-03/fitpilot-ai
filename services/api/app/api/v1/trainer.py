"""/trainer (M5 S3-S4, FR-11, FR-10, FR-02, FR-06; ADR-0016). Thin: parse, call the service, map
domain errors to HTTP. Role `trainer` and an active assignment, checked by
`services/gym_operations/access.py`; anyone else (members, admins, unassigned trainers, other
gyms) gets 404 `not_found`, never 403.

`GET  /trainer/members`                               assigned members with engagement
`GET  /trainer/members/{member_id}`                   plan, versions, workout summaries, progress
`POST /trainer/members/{member_id}/plan-modifications` the trainer's change (Idempotency-Key)
`GET  /trainer/escalations?status=`                   open + acknowledged by default, newest first
`POST /trainer/escalations`                           raise one for an assigned member
`POST /trainer/escalations/{id}/acknowledge|resolve`
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.api.v1.training_plans import modification_error
from app.core.config import Settings, get_settings
from app.models import EscalationStatus
from app.schemas.gym import (
    EscalationResolveRequest,
    EscalationView,
    TrainerEscalationRequest,
    TrainerMemberDetail,
    TrainerMemberSummary,
    TrainerPlanModificationRequest,
)
from app.schemas.plan import TrainingPlanOut
from app.schemas.workout_session import IDEMPOTENCY_KEY_PATTERN
from app.services.gym_operations import escalations, trainer
from app.services.gym_operations.access import ScopeNotFound
from app.services.plans import modification
from app.services.plans import service as plans

# 8 edits with a 200-character progression each plus a reason: well under 16 KB
MAX_BODY_BYTES = 16 * 1024
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))

IdempotencyKeyHeader = Annotated[
    str, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)
]


def not_found() -> HTTPException:
    return HTTPException(
        status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": "Not found"}
    )


def escalation_closed(e: escalations.EscalationClosed) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "escalation_resolved",
            "message": "That escalation is already resolved.",
            "status": e.status,
        },
    )


def escalation_view(e: Any) -> EscalationView:
    return EscalationView(
        id=e.id,
        gym_id=e.gym_id,
        member_id=e.member_id,
        source=e.source.value,
        reason_code=e.reason_code,
        note=e.note,
        status=e.status.value,
        resolution_code=e.resolution_code,
        resolution_note=e.resolution_note,
        plan_id=e.plan_id,
        created_at=e.created_at,
        updated_at=e.updated_at,
        resolved_by=e.resolved_by,
        resolved_at=e.resolved_at,
    )


@router.get("/members", response_model=list[TrainerMemberSummary])
def list_members(user: CurrentUser, db: DbSession) -> list[TrainerMemberSummary]:
    """The caller's assigned members whose membership is active and who agreed to share."""
    try:
        return trainer.list_members(db, user)
    except ScopeNotFound as e:
        raise not_found() from e


@router.get("/members/{member_id}", response_model=TrainerMemberDetail)
def member_detail(member_id: uuid.UUID, user: CurrentUser, db: DbSession) -> TrainerMemberDetail:
    """Current plan, plan versions, the last completed workout summaries and the progress view.
    Never nutrition, allergies, chats, consent records or profile constraints."""
    try:
        return trainer.member_detail(db, user, member_id)
    except ScopeNotFound as e:
        raise not_found() from e


@router.post(
    "/members/{member_id}/plan-modifications",
    response_model=TrainingPlanOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "not_found (no access) or plan_not_found (no active plan)"},
        409: {"description": "idempotency_key_reused or profile_required"},
        422: {"description": "plan_change_invalid, with the validator's issues"},
        429: {"description": "modification_limit_reached (with Retry-After)"},
    },
)
def change_plan(
    member_id: uuid.UUID,
    body: TrainerPlanModificationRequest,
    user: CurrentUser,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: IdempotencyKeyHeader,
) -> Any:
    """Change the member's active plan. Validated like every change; saved as a NEW active version
    (`source: trainer`, with the reason, which the member sees) that supersedes the old one. A
    pending proposal of the member's expires. 422: nothing saved. 200 `Idempotent-Replayed`: the
    key was used for this same change before."""
    try:
        result = trainer.change_plan(
            db,
            user,
            member_id,
            edits=body.edits,
            reason=body.reason,
            idempotency_key=idempotency_key,
            max_per_day=settings.plan_modifications_per_day,
        )
    except ScopeNotFound as e:
        raise not_found() from e
    except (plans.PlanNotFound, plans.ProfileRequired, modification.ModificationError) as e:
        raise modification_error(e) from e
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    return plans.to_out(result.plan)


@router.get("/escalations", response_model=list[EscalationView])
def list_escalations(
    user: CurrentUser,
    db: DbSession,
    status_filter: Annotated[EscalationStatus | None, Query(alias="status")] = None,
) -> list[EscalationView]:
    """Escalations of the caller's currently assigned members, newest first, at most 200. No
    `status`: open and acknowledged only; resolved ones only with `status=resolved`."""
    try:
        return [escalation_view(e) for e in escalations.queue(db, user, status_filter)]
    except ScopeNotFound as e:
        raise not_found() from e


@router.post("/escalations", response_model=EscalationView, status_code=status.HTTP_201_CREATED)
def raise_escalation(
    body: TrainerEscalationRequest, user: CurrentUser, db: DbSession
) -> EscalationView:
    """Raise an escalation (`source: trainer`) for one of the caller's assigned members."""
    try:
        escalation = escalations.raise_for_member(
            db, user, body.member_id, reason_code=body.reason_code, note=body.note
        )
    except ScopeNotFound as e:
        raise not_found() from e
    return escalation_view(escalation)


@router.post("/escalations/{escalation_id}/acknowledge", response_model=EscalationView)
def acknowledge(escalation_id: uuid.UUID, user: CurrentUser, db: DbSession) -> EscalationView:
    """open -> acknowledged; a repeat changes nothing. 409 `escalation_resolved` when resolved."""
    try:
        outcome = escalations.acknowledge(db, user, escalation_id)
    except ScopeNotFound as e:
        raise not_found() from e
    except escalations.EscalationClosed as e:
        raise escalation_closed(e) from e
    return escalation_view(outcome.escalation)


@router.post("/escalations/{escalation_id}/resolve", response_model=EscalationView)
def resolve(
    escalation_id: uuid.UUID, body: EscalationResolveRequest, user: CurrentUser, db: DbSession
) -> EscalationView:
    """Resolve with a fixed code and an optional note (never logged). Repeating the same
    resolution changes nothing; a different one on a resolved escalation is 409."""
    try:
        outcome = escalations.resolve(
            db, user, escalation_id, resolution_code=body.resolution_code, note=body.note
        )
    except ScopeNotFound as e:
        raise not_found() from e
    except escalations.EscalationClosed as e:
        raise escalation_closed(e) from e
    return escalation_view(outcome.escalation)
