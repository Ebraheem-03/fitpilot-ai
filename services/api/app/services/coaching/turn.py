"""`CoachTurn`: the model's whole output for one member message (ADR-0014 §7). Internal to the API.

- `intent`: `answer`, `propose_plan_change` (the only action the model can ask for), `high_risk`
  (a health question the router missed) or `unsupported`.
- `reply`: the text for the member. For a proposal it explains the suggestion only; the server
  adds what the backend actually did.
- `references`: what the reply relies on. Catalogue exercise ids, cue rule ids recorded in the
  member's sessions, and session refs (`S1` is the most recent). Each is checked against the
  context, and the cited cues the member sees are built from them.
- `plan_change`: present exactly when `intent` is `propose_plan_change`; `PlanEdit`s as in S5.

Under Groq's strict JSON schema every field is required, so "none" is `null` or `[]`.
"""

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.plan import EDITS, REASON_LENGTH, PlanEdit
from app.schemas.session import ExerciseId, RuleId
from app.services.llm import strict_json_schema

REPLY_LENGTH = 1200
MAX_REFERENCES = 10
MAX_SESSIONS = 5
SessionRef = Annotated[str, StringConstraints(pattern=r"^S[1-9]$")]
Intent = Literal["answer", "propose_plan_change", "high_risk", "unsupported"]
INTENTS: tuple[Intent, ...] = ("answer", "propose_plan_change", "high_risk", "unsupported")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TurnReferences(_Strict):
    exercise_ids: list[ExerciseId] = Field(max_length=MAX_REFERENCES)
    rule_ids: list[RuleId] = Field(max_length=MAX_REFERENCES)
    session_refs: list[SessionRef] = Field(max_length=MAX_SESSIONS)


class PlanChangeDraft(_Strict):
    edits: list[PlanEdit] = Field(min_length=EDITS[0], max_length=EDITS[1])
    # shown to the member with the proposal; training terms only. Whitespace-only is no reason
    # (S5 would refuse it with a ValueError).
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=REASON_LENGTH)
    ]


class CoachTurn(_Strict):
    intent: Intent
    reply: str = Field(min_length=1, max_length=REPLY_LENGTH)
    references: TurnReferences
    plan_change: PlanChangeDraft | None


def _strip_patterns(node: Any) -> None:
    """Strict mode's support for `pattern` isn't documented (ADR-0006); pydantic enforces it."""
    if isinstance(node, dict):
        node.pop("pattern", None)
        for value in node.values():
            _strip_patterns(value)
    elif isinstance(node, list):
        for value in node:
            _strip_patterns(value)


def wire_schema(exercise_ids: Sequence[str]) -> dict[str, Any]:
    """Strict JSON schema for CoachTurn with every exercise id narrowed to the catalogue."""
    schema = strict_json_schema(CoachTurn)
    _strip_patterns(schema)
    ids = {"type": "string", "enum": list(exercise_ids)}
    schema["$defs"]["TurnReferences"]["properties"]["exercise_ids"]["items"] = ids
    edit = schema["$defs"]["PlanEdit"]["properties"]
    edit["exercise_id"] = ids
    edit["new_exercise_id"] = {"anyOf": [ids, {"type": "null"}]}
    return schema
