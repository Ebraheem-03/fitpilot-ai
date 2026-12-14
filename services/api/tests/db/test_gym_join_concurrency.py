"""M5 S2: the one-gym rule holds under concurrent joins (FR-11, ADR-0016 §1).

Real threads, one DB session per request and committed data (`concurrency_helpers`). Joins of one
user run under a lock on the user row, so two simultaneous joins to different gyms can't both
pass the check, and two simultaneous joins to the same gym make one membership.
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from tests.auth_helpers import bearer
from tests.db.concurrency_helpers import LiveApi, run_together

JOIN = "/api/v1/gyms/join"


@pytest.fixture
def two_gyms(engine: Engine) -> Iterator[list[str]]:
    codes = ["ABCDEFGH23", "ABCDEFGH45"]
    with engine.begin() as conn:
        ids = [
            conn.scalar(
                text("INSERT INTO gyms (name, join_code) VALUES ('Race', :c) RETURNING id"),
                {"c": code},
            )
            for code in codes
        ]
    yield codes
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM gyms WHERE id = ANY(:ids)"), {"ids": ids})


def _join(live: LiveApi, sub: uuid.UUID, code: str) -> Any:
    body = {"join_code": code, "display_name": "Racer", "sharing_consent": True}
    return live.client().post(JOIN, json=body, headers=bearer(sub))


def test_concurrent_joins_to_two_gyms_make_one_membership(
    live: LiveApi, two_gyms: list[str]
) -> None:
    sub = uuid.uuid4()
    live.users.append(sub)
    responses = run_together(2, lambda i: _join(live, sub, two_gyms[i]))
    assert sorted(r.status_code for r in responses) == [201, 409]
    n = live.scalar("SELECT count(*) FROM gym_memberships WHERE user_id = :u", u=sub)
    assert n == 1


def test_concurrent_joins_to_one_gym_are_idempotent(live: LiveApi, two_gyms: list[str]) -> None:
    sub = uuid.uuid4()
    live.users.append(sub)
    responses = run_together(3, lambda _: _join(live, sub, two_gyms[0]))
    assert sorted(r.status_code for r in responses) == [200, 200, 201]
    assert len({r.json()["membership_id"] for r in responses}) == 1
