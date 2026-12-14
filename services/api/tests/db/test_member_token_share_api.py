"""Security audit M4 (major 2): one member cannot drain the process's shared daily token budget.

The share is charged per member across plans, nutrition and the coach (they share one client and
one ledger). A member over their share gets the existing busy answer (503 `coach_busy` with
Retry-After); other members are unaffected. Fake provider only.
"""

import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.services.llm import FakeReply
from tests.db import test_coach_api as coach_tests
from tests.db import test_nutrition_api as nutrition_tests
from tests.db.plan_helpers import generate as generate_plan
from tests.db.plan_helpers import llm, member
from tests.llm_helpers import VALID_PLAN

# Enough for one call of any feature (worst case reserved: prompt estimate + completion cap) and
# not for many.
SHARE = 9_000


def until_busy(call: Any, limit: int = 12) -> tuple[int, Any]:
    """Call until the member is told the coach is busy; returns how many calls were served."""
    for served in range(limit):
        r = call()
        if r.status_code == 503:
            return served, r
        assert r.status_code in (200, 201, 202), r.text
    raise AssertionError("the member was never limited")


def test_a_member_who_used_their_share_of_the_coach_is_busy_and_others_are_not(
    api: TestClient,
) -> None:
    sub, a = coach_tests.with_plan(api, consented=True)
    _, b = coach_tests.with_plan(api, consented=True)
    with llm(member_daily_token_share=SHARE) as (client, _):
        served, busy = until_busy(
            lambda: coach_tests.ask(api, a, "What is on Monday?", key=f"share-a-{uuid.uuid4()}")
        )
        assert served >= 1
        assert busy.json()["detail"]["code"] == "coach_busy"
        assert int(busy.headers["retry-after"]) > 0
        assert client.budget.ledger.member_reserved(str(sub)) == 0
        # b's first message is served although a is used up
        ok = coach_tests.ask(api, b, "What is on Monday?", key=f"share-b-{uuid.uuid4()}")
        assert ok.status_code == 200, ok.text
        # a stays limited, across features
        assert generate_plan(api, a).status_code == 503


def test_the_share_covers_plans_and_is_per_member(api: TestClient) -> None:
    _, a = member(api)
    _, b = member(api)
    with llm(*[FakeReply.ok(VALID_PLAN)] * 12, member_daily_token_share=SHARE):
        served, busy = until_busy(lambda: generate_plan(api, a))
        assert served >= 1 and busy.json()["detail"]["code"] == "coach_busy"
        assert generate_plan(api, b).status_code == 201


def test_the_share_covers_meal_plans(api: TestClient) -> None:
    _, a = nutrition_tests.member(api)
    _, b = nutrition_tests.member(api)
    with llm(member_daily_token_share=SHARE):
        served, busy = until_busy(lambda: nutrition_tests.generate(api, a))
        assert served >= 1 and busy.json()["detail"]["code"] == "coach_busy"
        assert nutrition_tests.generate(api, b).status_code == 201
