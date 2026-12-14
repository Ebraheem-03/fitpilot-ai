"""The pydantic system-health model must match the zod contract exported to JSON Schema (FR-13)."""

import json
from pathlib import Path
from typing import Any, get_args

from pydantic import TypeAdapter

from app.core.metrics import HTTP_METHODS, LLM_FEATURES
from app.schemas import system_health as sh
from app.schemas.session import TrackingDegradedReason
from app.services import readiness
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod() -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / "system-health.schema.json").read_text())
    return schema


def test_system_health_matches() -> None:
    mirror = TypeAdapter(sh.SystemHealth).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod())


def test_labels_match_what_the_counters_emit() -> None:
    assert set(get_args(sh.HttpMethodLabel)) == HTTP_METHODS | {"OTHER"}
    assert get_args(sh.LlmFeature) == LLM_FEATURES
    assert get_args(sh.NotReadyReason) == get_args(readiness.NotReadyReason)
    assert sh.TRACKING_REASON_COUNT == len(get_args(TrackingDegradedReason))
