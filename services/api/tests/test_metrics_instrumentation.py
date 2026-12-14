"""The single LLM instrumentation point (`LLMClient._log`) feeds the system-health counters per
feature, with failure codes, tokens and cost, and nothing from the prompt or output."""

import json
from collections.abc import Iterator

import pytest
from pydantic import BaseModel, ConfigDict

from app.core.metrics import metrics
from app.services.coaching.generator import SCHEMA_NAME as COACH_SCHEMA
from app.services.llm import FakeReply, LLMBusy, LLMUnavailable, Message
from app.services.llm.client import FEATURE_BY_SCHEMA
from app.services.nutrition.generator import SCHEMA_NAME as MEAL_SCHEMA
from app.services.plans.generator import SCHEMA_NAME as PLAN_SCHEMA
from tests.llm_helpers import fake_client


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str


PRIVATE_TEXT = "private-member-message"
MESSAGES: list[Message] = [{"role": "user", "content": PRIVATE_TEXT}]


@pytest.fixture(autouse=True)
def fresh() -> Iterator[None]:
    metrics.reset()
    yield
    metrics.reset()


def window() -> dict:  # type: ignore[type-arg]
    return metrics.snapshot()["llm"]["window"]  # type: ignore[no-any-return]


def test_feature_map_names_the_real_schemas() -> None:
    expected = {PLAN_SCHEMA: "plans", MEAL_SCHEMA: "nutrition", COACH_SCHEMA: "coach"}
    assert FEATURE_BY_SCHEMA == expected


def test_ok_and_invalid_calls_are_counted_per_feature() -> None:
    client, _, _ = fake_client(FakeReply.ok({"title": "secret-output"}), FakeReply.ok({"bad": 1}))
    kw = {"schema_name": PLAN_SCHEMA, "prompt_version": "plan-v1"}
    client.generate_structured(Answer, MESSAGES, **kw)
    client.generate_structured(Answer, MESSAGES, **kw, attempt=2)

    (plans,) = window()["features"]
    assert plans["feature"] == "plans"
    assert (plans["calls"], plans["failures"]) == (2, 1)
    assert plans["failures_by_code"] == {"invalid_output": 1}
    assert plans["tokens_in"] > 0 and plans["p95_ms"] is not None
    out = json.dumps(metrics.snapshot())
    assert PRIVATE_TEXT not in out and "secret-output" not in out


def test_provider_failures_keep_their_reason_code() -> None:
    client, _, _ = fake_client(FakeReply.rate_limited(1715.0), FakeReply.unavailable("auth"))
    with pytest.raises(LLMBusy):
        client.generate_structured(Answer, MESSAGES, schema_name=COACH_SCHEMA, prompt_version="c")
    with pytest.raises(LLMUnavailable):
        client.generate_structured(Answer, MESSAGES, schema_name=MEAL_SCHEMA, prompt_version="m")

    features = {f["feature"]: f for f in window()["features"]}
    assert features["coach"]["failures_by_code"] == {"rate_limited": 1}
    assert features["nutrition"]["failures_by_code"] == {"auth": 1}


def test_unknown_schema_is_other() -> None:
    client, _, _ = fake_client(FakeReply.ok({"title": "x"}))
    client.generate_structured(Answer, MESSAGES, schema_name="answer", prompt_version="t")
    assert [f["feature"] for f in window()["features"]] == ["other"]
