"""The pydantic account export and deletion shapes must match the zod contract exported to JSON
Schema (FR-01, M5 S7)."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models import ExperienceLevel as ExperienceLevelModel
from app.models import Goal as GoalModel
from app.models import SessionEventType, SessionStatus
from app.models import UserStatus as UserStatusModel
from app.schemas.account import (
    AccountDeletionRequest,
    AccountExport,
    ExperienceLevel,
    Goal,
    SessionEventCounts,
    UserStatus,
)
from app.schemas.account import SessionStatus as SessionStatusLiteral
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


@pytest.mark.parametrize(
    ("model", "file"),
    [
        (AccountExport, "account-export.schema.json"),
        (AccountDeletionRequest, "account-deletion-request.schema.json"),
    ],
)
def test_account_shapes_match(model: type[BaseModel], file: str) -> None:
    mirror = TypeAdapter(model).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod(file))


@pytest.mark.parametrize(
    ("literal", "enum"),
    [
        (Goal, GoalModel),
        (ExperienceLevel, ExperienceLevelModel),
        (UserStatus, UserStatusModel),
        (SessionStatusLiteral, SessionStatus),
    ],
)
def test_enums_match_the_database(literal: Any, enum: Any) -> None:
    assert list(get_args(literal)) == [m.value for m in enum]


def test_every_event_type_is_counted() -> None:
    fields = set(SessionEventCounts.model_fields) - {"total"}
    assert fields == {t.value for t in SessionEventType}


def test_deletion_needs_the_literal_word() -> None:
    assert AccountDeletionRequest.model_validate({"confirm": "DELETE"}).confirm == "DELETE"
    for bad in ({}, {"confirm": "delete"}, {"confirm": "DELETE", "extra": 1}):
        with pytest.raises(ValidationError):
            AccountDeletionRequest.model_validate(bad)
