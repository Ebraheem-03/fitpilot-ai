"""/escalations: the member's side of human review (M5 S4, FR-06, FR-11; ADR-0016 §5).

`POST /escalations`    "ask my trainer": a fixed reason and an optional note (never logged). 201
                       when created; 200 with the open request when one exists in that gym; 409
                       `no_trainer` without an assigned trainer who can see the member.
`GET  /escalations/me` the caller's escalations (codes and dates, newest first) with the trainer's
                       resolution note, which is their answer to the member. Never the member's
                       own note back, never logged.

`safety_notice` is true for `pain_or_discomfort`: the web shows its fixed "stop and see a qualified
professional" line. The API carries only the flag, never medical text.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.models import Escalation
from app.schemas.gym import MemberEscalationRequest, MemberEscalationView
from app.services.gym_operations import escalations

MAX_BODY_BYTES = 4 * 1024
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))


def member_view(e: Escalation) -> MemberEscalationView:
    return MemberEscalationView(
        id=e.id,
        gym_id=e.gym_id,
        source=e.source.value,
        reason_code=e.reason_code,
        status=e.status.value,
        created_at=e.created_at,
        resolution_code=e.resolution_code,
        resolution_note=e.resolution_note,
        resolved_at=e.resolved_at,
        safety_notice=escalations.safety_notice(e),
    )


@router.post(
    "",
    response_model=MemberEscalationView,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": MemberEscalationView, "description": "The open request, returned again"},
        409: {"description": "no_trainer"},
    },
)
def ask_trainer(
    body: MemberEscalationRequest, user: CurrentUser, db: DbSession, response: Response
) -> Any:
    try:
        outcome = escalations.ask_trainer(
            db, user, reason_code=body.reason_code, note=body.note, gym_id=body.gym_id
        )
    except escalations.NoTrainer as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "no_trainer", "message": "You have no trainer to ask yet."},
        ) from e
    if not outcome.changed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    return member_view(outcome.escalation)


@router.get("/me", response_model=list[MemberEscalationView])
def my_escalations(user: CurrentUser, db: DbSession) -> list[MemberEscalationView]:
    return [member_view(e) for e in escalations.list_mine(db, user)]
