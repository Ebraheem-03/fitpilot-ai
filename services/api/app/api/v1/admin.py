"""/admin: running a gym (FR-11, ADR-0016 §2, §6; M5 S2). Thin: parse, call
`services/gym_operations/admin.py`, map refusals to HTTP.

Gym admin (role `gym_admin` + an active membership of that gym):
  `GET /admin/gyms`                                   gyms I manage (a platform admin: every gym)
  `GET /admin/gyms/{gym_id}/members`                  membership facts + engagement, paged
  `PATCH /admin/gyms/{gym_id}/members/{user_id}`      status active | paused | cancelled
  `PUT|DELETE /admin/gyms/{gym_id}/members/{user_id}/trainer`   assign / end the trainer
  `POST /admin/gyms/{gym_id}/members/{user_id}/role`  member <-> trainer
  `GET /admin/gyms/{gym_id}/join-code`, `POST .../join-code/rotate`
  `GET /admin/gyms/{gym_id}/audit-events?before=&limit=`   newest first
  `GET /admin/analytics?gym_id=`                      aggregates only
Platform admin: `POST /admin/gyms`, `POST /admin/gyms/{gym_id}/admins`.

Every refusal of scope is **404** (`not_found`), never 403, for every caller who isn't the gym's
admin (or, for the platform endpoints, a platform admin): nobody can probe which gyms or members
exist. A broken rule the caller may know about is 409 with a fixed `code`.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status
from pydantic import AwareDatetime

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.api.v1.gyms import refuse
from app.models import MembershipStatus
from app.schemas.gym import GymMembershipView, TrainerAssignmentView
from app.schemas.gym_admin import (
    AUDIT_PAGE,
    MEMBER_PAGE,
    AdminAuditEventPage,
    AdminMemberPage,
    GymAdminAppointRequest,
    GymAnalytics,
    GymCreateRequest,
    GymSummary,
    GymSummaryList,
    JoinCodeView,
    MembershipStatusUpdate,
    RoleChangeRequest,
    TrainerAssignmentRequest,
)
from app.services.gym_operations import admin
from app.services.gym_operations.access import ScopeNotFound
from app.services.gym_operations.errors import GymConflict

MAX_BODY_BYTES = 4 * 1024
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"description": "not_found: no such gym or member, or not yours to manage"}
}
REFUSALS = (ScopeNotFound, GymConflict)


@router.get("/gyms", response_model=GymSummaryList, responses=NOT_FOUND)
def list_gyms(user: CurrentUser, db: DbSession) -> Any:
    try:
        return admin.list_gyms(db, user)
    except REFUSALS as e:
        refuse(e)


@router.post(
    "/gyms", response_model=GymSummary, status_code=status.HTTP_201_CREATED, responses=NOT_FOUND
)
def create_gym(body: GymCreateRequest, user: CurrentUser, db: DbSession) -> Any:
    try:
        return admin.create_gym(db, user, body.name)
    except REFUSALS as e:
        refuse(e)


@router.post(
    "/gyms/{gym_id}/admins",
    response_model=GymMembershipView,
    responses={**NOT_FOUND, 409: {"description": "already_in_a_gym, role_not_changeable"}},
)
def appoint_gym_admin(
    gym_id: uuid.UUID, body: GymAdminAppointRequest, user: CurrentUser, db: DbSession
) -> Any:
    try:
        return admin.appoint_gym_admin(db, user, gym_id, body.user_id)
    except REFUSALS as e:
        refuse(e)


@router.get("/gyms/{gym_id}/members", response_model=AdminMemberPage, responses=NOT_FOUND)
def list_members(
    gym_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=MEMBER_PAGE[1])] = MEMBER_PAGE[0],
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    try:
        return admin.member_page(db, user, gym_id, limit=limit, offset=offset)
    except REFUSALS as e:
        refuse(e)


@router.patch(
    "/gyms/{gym_id}/members/{user_id}",
    response_model=GymMembershipView,
    responses={**NOT_FOUND, 409: {"description": "role_not_changeable"}},
)
def set_member_status(
    gym_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MembershipStatusUpdate,
    user: CurrentUser,
    db: DbSession,
) -> Any:
    try:
        return admin.set_member_status(db, user, gym_id, user_id, MembershipStatus(body.status))
    except REFUSALS as e:
        refuse(e)


@router.put(
    "/gyms/{gym_id}/members/{user_id}/trainer",
    response_model=TrainerAssignmentView,
    responses={
        **NOT_FOUND,
        409: {"description": "not_a_member, sharing_consent_missing, not_a_trainer_here"},
    },
)
def assign_trainer(
    gym_id: uuid.UUID,
    user_id: uuid.UUID,
    body: TrainerAssignmentRequest,
    user: CurrentUser,
    db: DbSession,
) -> Any:
    try:
        return admin.assign_trainer(db, user, gym_id, user_id, body.trainer_id)
    except REFUSALS as e:
        refuse(e)


@router.delete(
    "/gyms/{gym_id}/members/{user_id}/trainer",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=NOT_FOUND,
)
def unassign_trainer(
    gym_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> Response:
    try:
        admin.unassign_trainer(db, user, gym_id, user_id)
    except REFUSALS as e:
        refuse(e)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/gyms/{gym_id}/members/{user_id}/role",
    response_model=GymMembershipView,
    responses={**NOT_FOUND, 409: {"description": "role_not_changeable, membership_not_active"}},
)
def change_role(
    gym_id: uuid.UUID,
    user_id: uuid.UUID,
    body: RoleChangeRequest,
    user: CurrentUser,
    db: DbSession,
) -> Any:
    try:
        return admin.change_role(db, user, gym_id, user_id, body.role)
    except REFUSALS as e:
        refuse(e)


@router.get("/gyms/{gym_id}/join-code", response_model=JoinCodeView, responses=NOT_FOUND)
def get_join_code(gym_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Any:
    try:
        return admin.join_code(db, user, gym_id)
    except REFUSALS as e:
        refuse(e)


@router.post("/gyms/{gym_id}/join-code/rotate", response_model=JoinCodeView, responses=NOT_FOUND)
def rotate_join_code(gym_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Any:
    try:
        return admin.rotate_join_code(db, user, gym_id)
    except REFUSALS as e:
        refuse(e)


@router.get("/gyms/{gym_id}/audit-events", response_model=AdminAuditEventPage, responses=NOT_FOUND)
def audit_events(
    gym_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    before: Annotated[AwareDatetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=AUDIT_PAGE[1])] = AUDIT_PAGE[0],
) -> Any:
    try:
        return admin.audit_page(db, user, gym_id, limit=limit, before=before)
    except REFUSALS as e:
        refuse(e)


@router.get("/analytics", response_model=GymAnalytics, responses=NOT_FOUND)
def analytics(gym_id: Annotated[uuid.UUID, Query()], user: CurrentUser, db: DbSession) -> Any:
    try:
        return admin.analytics(db, user, gym_id)
    except REFUSALS as e:
        refuse(e)
