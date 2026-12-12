"""The pydantic progress models must match the zod contract exported to JSON Schema (FR-10)."""

import json
from pathlib import Path
from typing import Any, get_args

from pydantic import TypeAdapter

from app.schemas.progress import (
    ADJUSTMENT_RULES,
    DEFAULT_WEEKS,
    AdjustmentRuleId,
    AdjustmentSuggestions,
    ProgressSummary,
)
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


def test_progress_summary_matches() -> None:
    mirror = TypeAdapter(ProgressSummary).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod("progress-summary.schema.json"))


def test_adjustment_suggestions_match() -> None:
    mirror = TypeAdapter(AdjustmentSuggestions).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod("adjustment-suggestions.schema.json"))


def test_rule_ids_match() -> None:
    zod = _zod("adjustment-suggestions.schema.json")
    items = zod["properties"]["suggestions"]["items"]
    assert items["properties"]["rule_id"]["enum"] == list(get_args(AdjustmentRuleId))
    assert list(ADJUSTMENT_RULES) == list(get_args(AdjustmentRuleId))


def test_default_window_is_inside_the_limits() -> None:
    weeks = _zod("progress-summary.schema.json")["properties"]["weeks"]
    assert weeks["minimum"] <= DEFAULT_WEEKS <= weeks["maximum"]
