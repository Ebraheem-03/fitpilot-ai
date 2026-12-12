"""The pydantic coach models must match the zod contract exported to JSON Schema (FR-09,
ADR-0014), and enforce the same invariants as packages/exercise-contracts/test/coach.test.ts."""

import json
import uuid
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.schemas import coach as c
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"
NOW = "2026-12-12T10:00:00+00:00"
ID = str(uuid.uuid4())


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


@pytest.mark.parametrize(
    ("file", "model"),
    [
        ("coach-message-request.schema.json", c.CoachMessageRequest),
        ("coach-reply.schema.json", c.CoachReply),
        ("coach-conversation.schema.json", c.CoachConversation),
        ("coach-conversation-summary.schema.json", c.CoachConversationSummary),
        ("chat-consent-grant.schema.json", c.ChatConsentGrant),
        ("chat-consent-status.schema.json", c.ChatConsentStatus),
    ],
)
def test_mirror_matches_the_zod_contract(file: str, model: Any) -> None:
    mirror = TypeAdapter(model).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod(file))


def test_enums_and_consent_version_match() -> None:
    message = _zod("coach-reply.schema.json")["properties"]["member_message"]["properties"]
    outcome = next(b for b in message["outcome"]["anyOf"] if b.get("type") == "string")
    assert outcome["enum"] == list(get_args(c.CoachOutcome)) == list(c.COACH_OUTCOMES)
    error = next(b for b in message["proposal_error"]["anyOf"] if b.get("type") == "object")
    assert error["properties"]["code"]["enum"] == list(get_args(c.CoachProposalErrorCode))
    grant = _zod("chat-consent-grant.schema.json")["properties"]["version"]
    assert (grant["minimum"], grant["maximum"]) == (1, c.CHAT_CONSENT_VERSION)


def _member(**changes: Any) -> dict[str, Any]:
    return {
        "id": ID,
        "role": "member",
        "content": "What is on Monday?",
        "created_at": NOW,
        "outcome": None,
        "cited_cues": [],
        "proposal": None,
        "proposal_error": None,
        **changes,
    }


def _assistant(**changes: Any) -> dict[str, Any]:
    return _member(role="assistant", content="Monday is a full-body day.", outcome="answer") | (
        changes
    )


def _ok(model: type[BaseModel], data: Any) -> bool:
    try:
        model.model_validate(data)
    except ValidationError:
        return False
    return True


def test_message_invariants_match_the_contract() -> None:
    assert _ok(c.CoachMessage, _member()) and _ok(c.CoachMessage, _assistant())
    assert not _ok(c.CoachMessage, _member(outcome="answer"))
    assert not _ok(c.CoachMessage, _assistant(outcome=None))
    proposal = {"plan_id": ID, "version": 2, "status": "proposed"}
    assert _ok(c.CoachMessage, _assistant(outcome="proposal", proposal=proposal))
    assert not _ok(c.CoachMessage, _assistant(proposal=proposal))
    error = {"code": "proposal_pending", "issues": []}
    assert _ok(c.CoachMessage, _assistant(outcome="proposal_not_made", proposal_error=error))
    assert not _ok(c.CoachMessage, _assistant(proposal_error=error))


def test_reply_ids_follow_stored() -> None:
    unstored = {
        "conversation_id": None,
        "stored": False,
        "member_message": _member(id=None),
        "assistant_message": _assistant(id=None),
    }
    assert _ok(c.CoachReply, unstored)
    assert not _ok(c.CoachReply, {**unstored, "conversation_id": ID})
    stored = {
        "conversation_id": ID,
        "stored": True,
        "member_message": _member(),
        "assistant_message": _assistant(),
    }
    assert _ok(c.CoachReply, stored)
    assert not _ok(c.CoachReply, {**stored, "assistant_message": _assistant(id=None)})


def test_request_strips_and_bounds_the_message() -> None:
    assert c.CoachMessageRequest.model_validate({"message": "  Hi  "}).message == "Hi"
    assert not _ok(c.CoachMessageRequest, {"message": "   "})
    assert not _ok(c.CoachMessageRequest, {"message": "x" * 1001})
    assert not _ok(c.CoachMessageRequest, {"message": "Hi", "user_id": ID})
