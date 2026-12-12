"""Real concurrency for plan changes (M4 S5, blueprint §7): double-clicks, retries and a
regeneration racing a confirmation must leave exactly one active plan and no duplicate versions.
Threads, separate database sessions, committed data (concurrency_helpers)."""

import uuid
from typing import Any

from app.services.llm import FakeReply
from tests.db.concurrency_helpers import LiveApi, run_together
from tests.db.plan_helpers import GENERATE, llm
from tests.db.test_plan_modification import MODIFY, PLANS, adjust
from tests.llm_helpers import VALID_PLAN, plan

N = 6


def with_plan(live: LiveApi) -> dict[str, str]:
    h = live.member()
    with llm(FakeReply.ok(VALID_PLAN)):
        r = live.client().post(GENERATE, headers={**h, "Idempotency-Key": f"plan-{uuid.uuid4()}"})
    assert r.status_code == 201
    return h


def propose(live: LiveApi, h: dict[str, str], key: str, **body: Any) -> Any:
    return live.client().post(
        MODIFY,
        json={"edits": [adjust(sets=4)], **body},
        headers={**h, "Idempotency-Key": key},
    )


def count(live: LiveApi, status: str) -> int:
    return int(live.scalar("SELECT count(*) FROM training_plans WHERE status = :s", s=status))


def test_concurrent_changes_with_one_key_make_one_version(live: LiveApi) -> None:
    h = with_plan(live)
    responses = run_together(N, lambda _: propose(live, h, "mod-key-shared-1", apply=True))
    assert sorted(r.status_code for r in responses) == [200] * (N - 1) + [201]
    assert len({r.json()["id"] for r in responses}) == 1
    assert live.scalar("SELECT count(*) FROM training_plans") == 2
    assert (count(live, "active"), count(live, "superseded")) == (1, 1)


def test_concurrent_proposals_leave_exactly_one_pending(live: LiveApi) -> None:
    h = with_plan(live)
    responses = run_together(N, lambda i: propose(live, h, f"mod-key-race-{i}"))
    assert sorted(r.status_code for r in responses) == [201] + [409] * (N - 1)
    assert {r.json()["detail"]["code"] for r in responses if r.status_code == 409} == {
        "proposal_pending"
    }
    assert count(live, "proposed") == 1 and live.scalar("SELECT count(*) FROM training_plans") == 2


def test_concurrent_confirmations_activate_once_and_replay_the_rest(live: LiveApi) -> None:
    h = with_plan(live)
    proposal = propose(live, h, "mod-key-confirm-1").json()
    responses = run_together(
        N, lambda _: live.client().post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    )
    assert [r.status_code for r in responses] == [200] * N
    assert sum(1 for r in responses if "idempotent-replayed" not in r.headers) == 1
    assert count(live, "active") == 1 and count(live, "superseded") == 1
    assert live.scalar("SELECT status FROM training_plans WHERE id = :i", i=proposal["id"]) == (
        "active"
    )


def test_confirm_racing_decline_has_one_winner_and_the_loser_is_a_conflict_or_replay(
    live: LiveApi,
) -> None:
    h = with_plan(live)
    proposal = propose(live, h, "mod-key-flip-1").json()

    def work(i: int) -> Any:
        action = "confirm" if i % 2 == 0 else "decline"
        return live.client().post(f"{PLANS}/{proposal['id']}/{action}", headers=h)

    responses = run_together(N, work)
    final = live.scalar("SELECT status FROM training_plans WHERE id = :i", i=proposal["id"])
    assert final in ("active", "declined")
    # whoever lost the race for the decision was told so (409), never half-applied
    wins = "confirm" if final == "active" else "decline"
    for i, r in enumerate(responses):
        action = "confirm" if i % 2 == 0 else "decline"
        assert r.status_code == (200 if action == wins else 409)
    assert count(live, "active") == 1  # the original plan, or the confirmed proposal


def test_a_regeneration_racing_a_confirmation_leaves_one_active_plan(live: LiveApi) -> None:
    h = with_plan(live)
    proposal = propose(live, h, "mod-key-regen-1").json()
    with llm(FakeReply.ok(plan(rationale="Regenerated."))):

        def work(i: int) -> Any:
            client = live.client()
            if i == 0:
                return client.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
            return client.post(GENERATE, headers={**h, "Idempotency-Key": "plan-regen-race-1"})

        confirm, generate = run_together(2, work)
    assert generate.status_code == 201
    assert confirm.status_code in (200, 409)
    assert count(live, "active") == 1 and count(live, "proposed") == 0
    # the regenerated plan is the newest version and is the active one either way
    assert (
        live.scalar("SELECT status FROM training_plans ORDER BY version DESC LIMIT 1") == "active"
    )
