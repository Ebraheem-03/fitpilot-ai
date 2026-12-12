"""Real concurrency for rule-based adjustment proposals (M4 S6, blueprint §7): a double click or a
retry with the same evidence must store one proposal. Threads, separate database sessions,
committed data (concurrency_helpers)."""

import uuid
from typing import Any

from app.services.llm import FakeReply
from tests.db.concurrency_helpers import LiveApi, run_together
from tests.db.plan_helpers import GENERATE, llm
from tests.db.progress_helpers import PROPOSE
from tests.db.session_helpers import SESSIONS
from tests.llm_helpers import VALID_PLAN

N = 6


def member_with_two_full_mondays(live: LiveApi) -> dict[str, str]:
    h = live.member()
    api = live.client()
    with llm(FakeReply.ok(VALID_PLAN)):
        plan = api.post(GENERATE, headers={**h, "Idempotency-Key": f"plan-{uuid.uuid4()}"}).json()
    for _ in range(2):
        sid = api.post(
            SESSIONS, json={"training_plan_id": plan["id"], "plan_day_index": 0}, headers=h
        ).json()["id"]
        events: list[dict[str, Any]] = [
            {
                "type": "set_logged",
                "session_id": sid,
                "exercise_id": "bodyweight_squat",
                "occurred_at": f"2026-12-12T09:00:0{i}+00:00",
                "idempotency_key": f"set-{uuid.uuid4()}",
                "set_index": i,
                "reps": 10,
            }
            for i in range(3)
        ]
        assert (
            api.post(f"{SESSIONS}/{sid}/events", json={"events": events}, headers=h).status_code
            == 200
        )
        assert api.post(f"{SESSIONS}/{sid}/complete", json={}, headers=h).status_code == 200
    return h


def test_concurrent_proposals_from_the_same_evidence_make_one_proposal(live: LiveApi) -> None:
    h = member_with_two_full_mondays(live)
    responses = run_together(N, lambda _: live.client().post(PROPOSE, headers=h))
    assert sorted(r.status_code for r in responses) == [200] * (N - 1) + [201]
    assert len({r.json()["id"] for r in responses}) == 1
    assert live.scalar("SELECT count(*) FROM training_plans") == 2
    assert live.scalar("SELECT count(*) FROM training_plans WHERE status = 'proposed'") == 1
    assert live.scalar("SELECT count(*) FROM training_plans WHERE status = 'active'") == 1
