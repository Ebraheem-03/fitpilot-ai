"""The pydantic shapes of the gym admin API must match the zod contract exported to JSON Schema
(FR-11, ADR-0016, M5 S2)."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models.gym import JOIN_CODE_PATTERN as MODEL_JOIN_CODE_PATTERN
from app.schemas.gym_admin import (
    GYM_NAME,
    AdminAuditEventPage,
    AdminMemberPage,
    AssignableRole,
    GymAdminAppointRequest,
    GymAnalytics,
    GymCreateRequest,
    GymSummaryList,
    JoinCodeView,
    MembershipStatusUpdate,
    MyGymMembership,
    MyGymMemberships,
    RoleChangeRequest,
    TrainerAssignmentRequest,
)
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


@pytest.mark.parametrize(
    ("model", "file"),
    [
        (MyGymMemberships, "my-gym-memberships.schema.json"),
        (MyGymMembership, "my-gym-membership.schema.json"),
        (GymCreateRequest, "gym-create-request.schema.json"),
        (GymAdminAppointRequest, "gym-admin-appoint-request.schema.json"),
        (GymSummaryList, "gym-summary-list.schema.json"),
        (AdminMemberPage, "admin-member-page.schema.json"),
        (MembershipStatusUpdate, "membership-status-update.schema.json"),
        (TrainerAssignmentRequest, "trainer-assignment-request.schema.json"),
        (RoleChangeRequest, "role-change-request.schema.json"),
        (JoinCodeView, "join-code.schema.json"),
        (AdminAuditEventPage, "admin-audit-event-page.schema.json"),
        (GymAnalytics, "gym-analytics.schema.json"),
    ],
)
def test_gym_admin_shapes_match(model: type[BaseModel], file: str) -> None:
    mirror = TypeAdapter(model).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod(file))


def test_a_gym_admin_can_only_hand_out_member_or_trainer() -> None:
    assert get_args(AssignableRole) == ("member", "trainer")
    for role in ("gym_admin", "platform_admin"):
        with pytest.raises(ValidationError):
            RoleChangeRequest.model_validate({"role": role})


def test_limits_match_the_database() -> None:
    from app.models import Gym

    assert GYM_NAME[1] == Gym.__table__.c.name.type.length
    assert _zod("join-code.schema.json")["properties"]["join_code"]["pattern"] == (
        MODEL_JOIN_CODE_PATTERN
    )
    assert GymCreateRequest.model_validate({"name": "  Demo  "}).name == "Demo"
