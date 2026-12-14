"""The pydantic gym-operations models must match the zod contract exported to JSON Schema
(FR-11, ADR-0016)."""

import json
import re
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models import (
    AuditActorRole as AuditActorRoleModel,
)
from app.models import (
    EscalationSource as EscalationSourceModel,
)
from app.models import (
    EscalationStatus as EscalationStatusModel,
)
from app.models import (
    MembershipStatus as MembershipStatusModel,
)
from app.models import UserRole as UserRoleModel
from app.models import generate_join_code
from app.models.gym import DISPLAY_NAME_MAX
from app.models.gym import JOIN_CODE_PATTERN as MODEL_JOIN_CODE_PATTERN
from app.models.gym_operations import ESCALATION_NOTE_MAX
from app.schemas.gym import (
    DISPLAY_NAME,
    JOIN_CODE_PATTERN,
    NOTE_LENGTH,
    AuditActorRole,
    AuditEventView,
    EscalationResolveRequest,
    EscalationSource,
    EscalationStatus,
    EscalationView,
    GymJoinRequest,
    GymMembershipView,
    MemberEscalationRequest,
    MemberEscalationView,
    MembershipStatus,
    TrainerAssignmentView,
    TrainerEscalationRequest,
    TrainerMemberDetail,
    TrainerMemberSummary,
    TrainerPlanModificationRequest,
    UserRole,
)
from app.services.gym_operations import audit
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


@pytest.mark.parametrize(
    ("model", "file"),
    [
        (GymJoinRequest, "gym-join-request.schema.json"),
        (GymMembershipView, "gym-membership.schema.json"),
        (TrainerAssignmentView, "trainer-assignment.schema.json"),
        (AuditEventView, "audit-event.schema.json"),
        (EscalationView, "escalation.schema.json"),
        (TrainerMemberSummary, "trainer-member-summary.schema.json"),
        (TrainerMemberDetail, "trainer-member-detail.schema.json"),
        (TrainerPlanModificationRequest, "trainer-plan-modification-request.schema.json"),
        (MemberEscalationRequest, "member-escalation-request.schema.json"),
        (TrainerEscalationRequest, "trainer-escalation-request.schema.json"),
        (EscalationResolveRequest, "escalation-resolve-request.schema.json"),
        (MemberEscalationView, "member-escalation.schema.json"),
    ],
)
def test_gym_shapes_match(model: type[BaseModel], file: str) -> None:
    mirror = TypeAdapter(model).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod(file))


@pytest.mark.parametrize(
    ("literal", "enum"),
    [
        (UserRole, UserRoleModel),
        (MembershipStatus, MembershipStatusModel),
        (AuditActorRole, AuditActorRoleModel),
        (EscalationSource, EscalationSourceModel),
        (EscalationStatus, EscalationStatusModel),
    ],
)
def test_enums_match_the_database(literal: Any, enum: Any) -> None:
    assert list(get_args(literal)) == [m.value for m in enum]


def test_limits_match_the_database() -> None:
    assert JOIN_CODE_PATTERN == MODEL_JOIN_CODE_PATTERN
    assert re.match(JOIN_CODE_PATTERN, generate_join_code())
    assert DISPLAY_NAME[1] == DISPLAY_NAME_MAX
    assert NOTE_LENGTH == ESCALATION_NOTE_MAX
    join = _zod("gym-join-request.schema.json")["properties"]["join_code"]
    assert join["pattern"] == JOIN_CODE_PATTERN


def test_metadata_the_audit_writer_accepts_fits_the_contract() -> None:
    import uuid

    metadata = audit.validate_metadata(
        {"member_id": uuid.uuid4(), "to_status": "paused", "edits": 2, "has_note": True}
    )
    event = {
        "id": str(uuid.uuid4()),
        "created_at": "2026-12-14T10:00:00+00:00",
        "actor_id": None,
        "actor_role": "system",
        "action": "membership.status_changed",
        "target_type": "membership",
        "target_id": str(uuid.uuid4()),
        "gym_id": None,
        "metadata": metadata,
    }
    parsed = AuditEventView.model_validate(event)
    assert parsed.metadata["has_note"] is True and parsed.metadata["edits"] == 2


def test_joining_needs_the_sharing_agreement() -> None:
    body = {"join_code": generate_join_code(), "display_name": "  Sam  ", "sharing_consent": True}
    assert GymJoinRequest.model_validate(body).display_name == "Sam"
    for bad in ({"sharing_consent": False}, {"display_name": "   "}, {"join_code": "abc"}):
        with pytest.raises(ValidationError):
            GymJoinRequest.model_validate({**body, **bad})
