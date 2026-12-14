"""/gyms: a member joins and leaves a gym (FR-11, FR-01, ADR-0016 §1; M5 S2). Thin: parse, call
`services/gym_operations/membership.py`, map refusals to HTTP.

`POST /gyms/join`            join with the gym's code, a display name and the sharing agreement.
                             201 new, 200 when already a member (idempotent); 404 `gym_not_found`
                             for a code that matches no gym; 409 `already_in_a_gym` (one gym per
                             user in M5).
`GET /gyms/me`               the caller's membership, with their trainer's display name only.
`DELETE /gyms/me/{gym_id}`   leave: deletes the membership, ending trainer access at once.
"""

import uuid
from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.schemas.gym import GymJoinRequest
from app.schemas.gym_admin import MyGymMembership, MyGymMemberships
from app.services.gym_operations import membership
from app.services.gym_operations.access import ScopeNotFound
from app.services.gym_operations.errors import GymConflict

MAX_BODY_BYTES = 4 * 1024
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))


def refuse(e: Exception, not_found_code: str = "not_found") -> NoReturn:
    """404 for anything out of scope (ADR-0016 §2), 409 for a broken rule."""
    if isinstance(e, GymConflict):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail={"code": e.code, "message": e.message}
        ) from e
    raise HTTPException(
        status.HTTP_404_NOT_FOUND, detail={"code": not_found_code, "message": "Not found"}
    ) from e


@router.post(
    "/join",
    response_model=MyGymMembership,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"description": "gym_not_found"}, 409: {"description": "already_in_a_gym"}},
)
def join_gym(body: GymJoinRequest, user: CurrentUser, db: DbSession, response: Response) -> Any:
    try:
        result = membership.join_gym(db, user, body)
    except (ScopeNotFound, GymConflict) as e:
        refuse(e, "gym_not_found")
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result.membership


@router.get("/me", response_model=MyGymMemberships)
def my_gyms(user: CurrentUser, db: DbSession) -> Any:
    return membership.my_memberships(db, user)


@router.delete(
    "/me/{gym_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "not_found"}},
)
def leave_gym(gym_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    try:
        membership.leave_gym(db, user, gym_id)
    except ScopeNotFound as e:
        refuse(e)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
