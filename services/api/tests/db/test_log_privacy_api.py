"""Security audit M4 (major 1): no log record that carries a member id says the member raised a
health topic (ADR-0014 §8, ADR-0013). `log_event` adds `user_id` and `request_id` to every record,
so these events are emitted unlinked or only counted (core/logging.py `privacy_counters`).
"""

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.logging import JsonFormatter, privacy_counters
from tests.coach_helpers import turn
from tests.db import test_coach_api as coach_tests
from tests.db import test_nutrition_api as nutrition_tests

# Words that would tell a reader of the logs what a member raised, asked or was referred for.
HEALTH_WORDS = (
    "not_answered",
    "referred",
    "referral",
    "high_risk",
    "routed",
    "allergen",
    "medical_condition",
    "pregnancy",
    "eating_disorder",
    "energy_target_out_of_range",
    "restrictions_unsupported",
    "needs_review",
    "escalated",
)


def linked_records(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """Every record that carries a member id or a request id."""
    parsed = [json.loads(JsonFormatter().format(r)) for r in caplog.records if r.name != "httpx"]
    return [r for r in parsed if r.get("user_id") is not None or r.get("request_id") is not None]


def assert_no_health_words(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    mine = linked_records(caplog)
    assert mine, "expected the request's records to be linked to the member"
    for record in mine:
        text = json.dumps(record)
        for word in HEALTH_WORDS:
            assert word not in text, f"{word!r} in a record that carries a member id: {record}"
    return mine


def coach_event_shapes(records: list[dict[str, Any]]) -> list[tuple[str, tuple[str, ...]]]:
    return [(r["event"], tuple(sorted(r))) for r in records if r["logger"] == "fitpilot.coach"]


# --- coach -------------------------------------------------------------------------------------


def test_a_message_the_router_answers_is_not_distinguishable_in_member_records(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = coach_tests.with_plan(api, consented=True)
    caplog.clear()
    with coach_tests.coach_llm():
        normal = coach_tests.ask(api, h, "What is on Monday?", key="priv-normal-1").json()
    normal_records = assert_no_health_words(caplog)
    caplog.clear()
    with coach_tests.coach_llm() as fake:
        routed = coach_tests.ask(api, h, "My knee hurts when I squat", key="priv-routed-1").json()
    routed_records = assert_no_health_words(caplog)
    assert fake.calls == []
    assert normal["assistant_message"]["outcome"] != "routed"
    assert routed["assistant_message"]["outcome"] == "routed"
    # one identical shape for every reply, and the same set of linked events either way
    assert coach_event_shapes(routed_records) == coach_event_shapes(normal_records)
    assert [r["event"] for r in routed_records] == [r["event"] for r in normal_records]


def test_a_reply_the_model_flags_is_not_distinguishable_in_member_records(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = coach_tests.with_plan(api, consented=True)
    caplog.clear()
    flagged = turn(intent="high_risk", reply="That sounds serious.")
    with coach_tests.coach_llm(flagged):
        r = coach_tests.ask(api, h, "I get lightheaded during planks", key="priv-flag-123").json()
    assert r["assistant_message"]["outcome"] == "routed"
    flagged_records = assert_no_health_words(caplog)
    caplog.clear()
    with coach_tests.coach_llm():
        coach_tests.ask(api, h, "What is on Monday?", key="priv-normal-2")
    normal_records = assert_no_health_words(caplog)
    assert [r["event"] for r in flagged_records] == [r["event"] for r in normal_records]
    assert coach_event_shapes(flagged_records) == coach_event_shapes(normal_records)


def test_routed_and_flagged_exchanges_are_only_counted(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = coach_tests.with_plan(api, consented=True)
    before = privacy_counters.snapshot().get("coach.not_answered", 0)
    with coach_tests.coach_llm(turn(intent="high_risk", reply="That sounds serious.")):
        coach_tests.ask(api, h, "I get lightheaded during planks", key="priv-count-01")
        coach_tests.ask(api, h, "my back hurts", key="priv-count-02")
        coach_tests.ask(api, h, "What is on Monday?", key="priv-count-03")
    assert privacy_counters.snapshot()["coach.not_answered"] == before + 2


def test_the_telemetry_of_a_coach_reply_is_still_logged_unlinked(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = coach_tests.with_plan(api, consented=True)
    caplog.clear()
    with coach_tests.coach_llm():
        coach_tests.ask(api, h, "What is on Monday?", key="priv-stats-01")
    parsed = [json.loads(JsonFormatter().format(r)) for r in caplog.records]
    stats = [p for p in parsed if p["event"] == "coach.reply_stats"]
    assert len(stats) == 1
    assert stats[0]["user_id"] is None and stats[0]["request_id"] is None
    assert stats[0]["outcome"] == "answer" and stats[0]["tokens_in"] > 0
    calls = [p for p in parsed if p["event"] == "llm.call" and p["logger"] == "fitpilot.llm"]
    assert calls and all(c["user_id"] is None and c["request_id"] is None for c in calls)


# --- nutrition ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "screening",
    [
        {"medical_condition": True},
        {"pregnant_or_breastfeeding": True},
        {"eating_disorder": True},
    ],
)
def test_a_screening_referral_leaves_no_member_linked_trace_of_the_reason(
    api: TestClient, caplog: pytest.LogCaptureFixture, screening: dict[str, bool]
) -> None:
    caplog.set_level(logging.INFO)
    _, h = nutrition_tests.member(api)
    before = privacy_counters.snapshot().get("nutrition.referred", 0)
    caplog.clear()
    with nutrition_tests.llm():
        r = nutrition_tests.generate(api, h, **screening)
    assert r.json()["type"] == "referral"
    assert_no_health_words(caplog)
    assert privacy_counters.snapshot()["nutrition.referred"] == before + 1


def test_unsupported_targets_and_restrictions_leave_no_member_linked_trace(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    prefs = {**nutrition_tests.PREFS, "energy_target_kcal": 1000}
    _, h = nutrition_tests.member(api, prefs=prefs)
    caplog.clear()
    with nutrition_tests.llm():
        r = nutrition_tests.generate(api, h)
    assert r.json()["reasons"] == ["energy_target_out_of_range"]
    assert_no_health_words(caplog)


def test_a_plan_escalated_for_an_allergen_leaves_no_member_linked_trace(
    api: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = nutrition_tests.member(api)  # allergic to peanuts
    bad = nutrition_tests.planned()
    bad["days"][0]["meals"][0]["recipe_id"] = "peanut_banana_porridge"
    caplog.clear()
    r = nutrition_tests._escalate(api, h, bad)
    assert r.status_code == 202 and r.json()["meal_plan"]["status"] == "needs_review"
    mine = assert_no_health_words(caplog)
    assert any(m["event"] == "nutrition.generated" for m in mine)
    # the diagnostics exist, unlinked and without any ids
    parsed = [json.loads(JsonFormatter().format(x)) for x in caplog.records]
    stats = [p for p in parsed if p["event"] == "nutrition.plan_stats"]
    assert len(stats) == 1 and stats[0]["user_id"] is None and stats[0]["request_id"] is None
    assert "allergen" in stats[0]["issue_codes"] and "meal_plan_id" not in stats[0]


def test_an_active_and_an_escalated_plan_have_the_same_member_linked_shape(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = nutrition_tests.member(api)
    caplog.clear()
    with nutrition_tests.llm():
        assert nutrition_tests.generate(api, h).status_code == 201
    ok = assert_no_health_words(caplog)
    bad = nutrition_tests.planned()
    bad["days"][0]["meals"][0]["recipe_id"] = "peanut_banana_porridge"
    caplog.clear()
    nutrition_tests._escalate(api, h, bad)
    escalated = assert_no_health_words(caplog)

    def shapes(rs: list[dict[str, Any]]) -> list[tuple[str, tuple[str, ...]]]:
        return [(r["event"], tuple(sorted(r))) for r in rs if r["logger"] == "fitpilot.nutrition"]

    assert shapes(ok) == shapes(escalated)
