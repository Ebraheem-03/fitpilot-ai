"""Rule-based plan adjustments (FR-10, blueprint §7, M4 S6).

From what the member RECORDED against their current plan, fixed rules may propose a small change:

- `progress.two_full_sessions`: in each of the last two sessions of the same plan day, every
  planned set of an exercise was recorded at or above its target -> one more rep (or 5 s).
- `ease.two_hard_sessions`: the member reported difficulty 9 or 10 on the exercise in each of the
  last two such sessions -> one rep (or 5 s) fewer. It wins over the rule above.

A rule only PROPOSES (through `propose_modification`): the plan is the member's until they accept.
Every suggestion cites the sessions it used. Nothing is claimed about the body.
"""

import logging
import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PlanSource, PlanStatus, TrainingPlanRecord, WorkoutSession
from app.services.llm import ValidationIssue
from app.services.plans import modification
from app.services.plans.validation import medical_term_in
from tests.auth_helpers import bearer
from tests.db.plan_helpers import PLANS
from tests.db.progress_helpers import (
    ADJUSTMENTS,
    BRIDGE,
    CURRENT,
    PLANK,
    PROGRESS,
    PROPOSE,
    SQUAT,
    do_session,
    full_day,
    planned_member,
    sets,
)
from tests.db.session_helpers import SESSIONS, member
from tests.db.test_plan_modification import adjust, modify


def suggestions(api: TestClient, headers: dict[str, str]) -> Any:
    r = api.get(ADJUSTMENTS, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def propose(api: TestClient, headers: dict[str, str]) -> Any:
    return api.post(PROPOSE, headers=headers)


def by_exercise(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["exercise_id"]: s for s in body["suggestions"]}


def two_full_mondays(api: TestClient, h: dict[str, str], plan: dict[str, Any]) -> list[str]:
    return [full_day(api, h, plan, 0), full_day(api, h, plan, 0)]


def count_plans(db: Session, user_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(TrainingPlanRecord)
            .where(TrainingPlanRecord.user_id == user_id)
        )
        or 0
    )


# --- authorization: denial first ----------------------------------------------------------------


def test_anonymous_is_401(api: TestClient) -> None:
    assert api.get(ADJUSTMENTS).status_code == 401
    assert api.post(PROPOSE).status_code == 401


def test_another_member_gets_no_suggestions_from_my_sessions(api: TestClient) -> None:
    _, mine, plan = planned_member(api)
    two_full_mondays(api, mine, plan)
    assert suggestions(api, mine)["suggestions"]

    _, other, _ = planned_member(api)  # has a plan of their own, no sessions
    body = suggestions(api, other)
    assert body["suggestions"] == [] and body["pending"] is None
    r = propose(api, other)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_adjustments"


def test_a_member_without_a_plan_gets_an_empty_answer_and_cannot_propose(api: TestClient) -> None:
    h = member(api)
    body = suggestions(api, h)
    assert body == {"plan_id": None, "suggestions": [], "pending": None, "blocked": False}
    r = propose(api, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_adjustments"
    assert api.get(CURRENT, headers=h).status_code == 404


def test_another_member_cannot_decide_or_even_see_my_adjustment_proposal(
    api: TestClient, db: Session
) -> None:
    sub, mine, plan = planned_member(api)
    two_full_mondays(api, mine, plan)
    proposal = propose(api, mine).json()
    _, other, _ = planned_member(api)
    for action in ("confirm", "decline"):
        r = api.post(f"{PLANS}/{proposal['id']}/{action}", headers=other)
        assert r.status_code == 404
    assert api.get(f"{PLANS}/{proposal['id']}", headers=other).status_code == 404
    assert api.get(f"{PLANS}/proposals", headers=other).json() == []
    assert suggestions(api, other)["pending"] is None
    # still pending for the owner
    assert suggestions(api, mine)["pending"]["plan_id"] == proposal["id"]
    assert db.get(TrainingPlanRecord, uuid.UUID(proposal["id"])).status is PlanStatus.proposed  # type: ignore[union-attr]
    assert sub


def test_free_workouts_and_other_members_sessions_never_count(api: TestClient) -> None:
    """A session needs the member's own plan to be linked to; a free workout has no prescription
    to compare with."""
    _, h, plan = planned_member(api)
    for _ in range(3):
        do_session(api, h, None, 0, {SQUAT: sets(3, reps=10)})
    assert suggestions(api, h)["suggestions"] == []
    # starting a session against someone else's plan is refused, so it cannot become evidence
    _, other, _ = planned_member(api)
    r = api.post(
        SESSIONS, json={"training_plan_id": plan["id"], "plan_day_index": 0}, headers=other
    )
    assert r.status_code == 404


# --- the progress rule --------------------------------------------------------------------------


def test_two_full_sessions_of_the_same_day_suggest_one_more_rep_citing_both(
    api: TestClient,
) -> None:
    _, h, plan = planned_member(api)
    first, second = two_full_mondays(api, h, plan)
    body = suggestions(api, h)
    assert body["plan_id"] == plan["id"] and body["blocked"] is False

    squat = by_exercise(body)[SQUAT]
    assert squat["rule_id"] == "progress.two_full_sessions" and squat["day_of_week"] == "monday"
    assert (squat["before"]["reps"], squat["after"]["reps"]) == (10, 11)
    assert squat["after"]["sets"] == 3 and squat["after"]["rest_s"] == squat["before"]["rest_s"]
    # the sessions it used, newest first, with what was recorded in them
    assert [s["session_id"] for s in squat["sessions"]] == [second, first]
    assert squat["sessions"][0]["sets_recorded"] == 3 and squat["sessions"][0]["total_reps"] == 30
    assert squat["sessions"][0]["completed_at"]
    assert "11" in squat["summary"] and "10" in squat["summary"]

    # a timed exercise gains five seconds
    plank = by_exercise(body)[PLANK]
    assert (plank["before"]["duration_s"], plank["after"]["duration_s"]) == (30, 35)
    assert plank["after"]["reps"] is None
    assert set(by_exercise(body)) == {SQUAT, BRIDGE, PLANK}  # every Monday exercise met its target


def test_one_session_is_not_enough(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    assert suggestions(api, h)["suggestions"] == []


def test_a_set_below_target_or_a_missing_set_breaks_it(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    do_session(  # squat: only 2 sets; bridge: one set of 9 reps; plank complete
        api,
        h,
        plan,
        0,
        {
            SQUAT: sets(2, reps=10),
            BRIDGE: [{"reps": 10}, {"reps": 10}, {"reps": 9}],
            PLANK: sets(3, duration_s=30),
        },
    )
    assert set(by_exercise(suggestions(api, h))) == {PLANK}


def test_more_than_the_target_still_counts_as_full(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    for _ in range(2):
        do_session(api, h, plan, 0, {SQUAT: sets(4, reps=12)})
    assert by_exercise(suggestions(api, h))[SQUAT]["after"]["reps"] == 11


def test_a_skipped_exercise_breaks_the_run_for_that_exercise_only(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    do_session(
        api,
        h,
        plan,
        0,
        {SQUAT: sets(3, reps=10), BRIDGE: sets(3, reps=10)},
        skip=(PLANK,),
    )
    assert set(by_exercise(suggestions(api, h))) == {SQUAT, BRIDGE}


def test_an_exercise_left_out_of_the_latest_session_has_no_run(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10)})  # nothing recorded for the others
    assert set(by_exercise(suggestions(api, h))) == {SQUAT}


def test_only_the_latest_two_sessions_of_the_day_count(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    full_day(api, h, plan, 0)
    do_session(api, h, plan, 0, {SQUAT: sets(1, reps=5)})  # latest session fell short
    assert SQUAT not in by_exercise(suggestions(api, h))


def test_sessions_of_different_days_do_not_add_up(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    full_day(api, h, plan, 1)  # wednesday
    assert suggestions(api, h)["suggestions"] == []


def test_an_unfinished_session_is_not_evidence(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan, 0)
    assert api.post(SESSIONS, json={"training_plan_id": plan["id"], "plan_day_index": 0}, headers=h)
    assert suggestions(api, h)["suggestions"] == []


def test_no_suggestion_beyond_the_plan_limits(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    r = modify(api, h, adjust(reps=30), apply=True)
    assert r.status_code == 201
    plan = r.json()
    for _ in range(2):
        do_session(api, h, plan, 0, {SQUAT: sets(3, reps=30)})
    assert SQUAT not in by_exercise(suggestions(api, h))


def test_sessions_of_an_earlier_version_of_the_plan_do_not_count(api: TestClient) -> None:
    """After any new version the evidence starts again: the prescription the sessions were measured
    against is no longer the member's plan."""
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    changed = modify(api, h, adjust(reps=8), apply=True).json()
    assert changed["version"] == 2
    assert suggestions(api, h)["suggestions"] == []
    for _ in range(2):
        do_session(api, h, changed, 0, {SQUAT: sets(3, reps=8)})
    squat = by_exercise(suggestions(api, h))[SQUAT]
    assert (squat["before"]["reps"], squat["after"]["reps"]) == (8, 9)


# --- the ease rule ------------------------------------------------------------------------------


def test_difficulty_nine_or_ten_twice_suggests_one_fewer_rep(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    first = do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=9)})
    second = do_session(api, h, plan, 0, {SQUAT: sets(2, reps=7, perceived_difficulty=10)})
    squat = by_exercise(suggestions(api, h))[SQUAT]
    assert squat["rule_id"] == "ease.two_hard_sessions"
    assert (squat["before"]["reps"], squat["after"]["reps"]) == (10, 9)
    assert [s["session_id"] for s in squat["sessions"]] == [second, first]
    assert [s["perceived_difficulty"] for s in squat["sessions"]] == [10, 9]
    assert "9" in squat["summary"] and "10" in squat["summary"]


def test_hard_wins_over_full_and_one_hard_session_is_not_enough(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=9)})
    do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=5)})
    # full twice, but one of them was hard: neither rule fires
    assert SQUAT not in by_exercise(suggestions(api, h))

    # the latest two are now one easy and one hard: still nothing
    do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=9)})
    assert SQUAT not in by_exercise(suggestions(api, h))
    # two hard ones in a row, although every set was completed: the ease rule, never +1
    do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=10)})
    squat = by_exercise(suggestions(api, h))[SQUAT]
    assert squat["rule_id"] == "ease.two_hard_sessions" and squat["after"]["reps"] == 9


def test_a_full_but_hard_run_is_not_pushed_up(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    for _ in range(2):
        do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=9)})
    squat = by_exercise(suggestions(api, h))[SQUAT]
    assert squat["after"]["reps"] == 9  # ease, not progress


def test_a_timed_exercise_eases_by_five_seconds(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    for _ in range(2):
        do_session(api, h, plan, 0, {PLANK: sets(2, duration_s=20, perceived_difficulty=9)})
    plank = by_exercise(suggestions(api, h))[PLANK]
    assert (plank["before"]["duration_s"], plank["after"]["duration_s"]) == (30, 25)


# --- proposing ----------------------------------------------------------------------------------


def test_proposing_stores_one_proposal_and_leaves_the_plan_alone(
    api: TestClient, db: Session
) -> None:
    sub, h, plan = planned_member(api)
    first, second = two_full_mondays(api, h, plan)

    r = propose(api, h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["status"], body["source"]) == ("proposed", "adjustment_rule")
    assert body["parent_plan_id"] == plan["id"] and body["decided_at"] is None
    assert body["reason"] and len(body["reason"]) <= 200
    assert {c["after"]["exercise_id"] for c in body["changes"]} == {SQUAT, BRIDGE, PLANK}
    squat = next(c for c in body["changes"] if c["after"]["exercise_id"] == SQUAT)
    assert (squat["before"]["reps"], squat["after"]["reps"]) == (10, 11)

    # the member's plan is exactly as it was
    current = api.get(CURRENT, headers=h).json()
    assert current["id"] == plan["id"] and current["version"] == 1

    # what it cites is kept with the proposal and shown back, with the sessions' dates
    after = suggestions(api, h)
    assert after["blocked"] is True and after["pending"]["plan_id"] == body["id"]
    cited = {c["exercise_id"]: c for c in after["pending"]["citations"]}
    assert [s["session_id"] for s in cited[SQUAT]["sessions"]] == [second, first]
    assert all(s["completed_at"] for s in cited[SQUAT]["sessions"])
    assert cited[SQUAT]["rule_id"] == "progress.two_full_sessions"
    assert count_plans(db, sub) == 2


def test_proposing_twice_replays_the_same_proposal(api: TestClient, db: Session) -> None:
    sub, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    one = propose(api, h)
    two = propose(api, h)
    assert one.status_code == 201 and two.status_code == 200
    assert two.headers["Idempotent-Replayed"] == "true"
    assert one.json()["id"] == two.json()["id"]
    assert count_plans(db, sub) == 2


def test_the_idempotency_key_comes_from_the_cited_sessions(api: TestClient, db: Session) -> None:
    sub, h, plan = planned_member(api)
    first, second = two_full_mondays(api, h, plan)
    record = db.get(TrainingPlanRecord, uuid.UUID(propose(api, h).json()["id"]))
    assert record is not None and record.source is PlanSource.adjustment_rule
    assert record.idempotency_key.startswith("adjust:")
    metadata = record.generation_metadata["adjustments"]
    assert {m["exercise_id"] for m in metadata} == {SQUAT, BRIDGE, PLANK}
    assert all(set(m["session_ids"]) == {first, second} for m in metadata)
    assert sub


def test_a_pending_proposal_of_any_source_blocks_a_new_one(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    assert modify(api, h, adjust(sets=4)).status_code == 201  # the member's own, pending
    assert suggestions(api, h)["blocked"] is True
    r = propose(api, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "proposal_pending"


def test_accepting_makes_a_new_version_and_the_evidence_starts_again(
    api: TestClient, db: Session
) -> None:
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    proposal = propose(api, h).json()

    r = api.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "active"
    current = api.get(CURRENT, headers=h).json()
    assert current["version"] == 2 and current["source"] == "adjustment_rule"
    monday = next(d for d in current["plan"]["days"] if d["day_of_week"] == "monday")
    assert {e["exercise_id"]: e["reps"] for e in monday["exercises"]}[SQUAT] == 11
    versions = api.get(PLANS, headers=h).json()
    assert [(v["version"], v["status"]) for v in versions] == [(2, "active"), (1, "superseded")]

    # the old sessions were measured against the old prescription: nothing is suggested again
    after = suggestions(api, h)
    assert after["suggestions"] == [] and after["pending"] is None and after["blocked"] is False
    for _ in range(2):
        do_session(api, h, current, 0, {SQUAT: sets(3, reps=11)})
    assert by_exercise(suggestions(api, h))[SQUAT]["after"]["reps"] == 12


def test_declining_keeps_the_plan_and_the_same_evidence_is_not_offered_again(
    api: TestClient, db: Session
) -> None:
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    proposal = propose(api, h).json()
    assert api.post(f"{PLANS}/{proposal['id']}/decline", headers=h).status_code == 200

    assert api.get(CURRENT, headers=h).json()["id"] == plan["id"]
    after = suggestions(api, h)
    assert after["suggestions"] == [] and after["pending"] is None and after["blocked"] is False
    r = propose(api, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_adjustments"

    # a newer session changes the evidence, so the rule may speak again
    full_day(api, h, plan, 0)
    assert SQUAT in by_exercise(suggestions(api, h))
    assert propose(api, h).status_code == 201


def test_deleted_sessions_drop_out_of_the_citations_but_not_the_proposal(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    first, second = two_full_mondays(api, h, plan)
    proposal = propose(api, h).json()
    assert api.delete(f"{SESSIONS}/{first}", headers=h).status_code == 204
    cited = {c["exercise_id"]: c for c in suggestions(api, h)["pending"]["citations"]}
    assert [s["session_id"] for s in cited[SQUAT]["sessions"]] == [second]
    assert api.get(f"{PLANS}/{proposal['id']}", headers=h).json()["status"] == "proposed"


def test_a_change_the_plan_validator_would_refuse_is_never_offered(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The offered set is exactly what `propose_modification` accepts: a suggestion the validator
    would refuse (here: the timed one) is left out, and the rest still goes through."""
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    real = modification.issues_for_edits

    def refuse_plank(db: Session, user: Any, edits: Any, catalogue: Any = None) -> Any:
        found = real(db, user, edits, catalogue)
        if any(e.exercise_id == PLANK for e in edits):
            found.append(ValidationIssue("session_length", "too long"))
        return found

    monkeypatch.setattr(modification, "issues_for_edits", refuse_plank)
    assert set(by_exercise(suggestions(api, h))) == {SQUAT, BRIDGE}
    r = propose(api, h)
    assert r.status_code == 201
    assert {c["after"]["exercise_id"] for c in r.json()["changes"]} == {SQUAT, BRIDGE}


def test_a_set_the_validator_rejects_at_proposal_time_is_a_422_and_saves_nothing(
    api: TestClient,
) -> None:
    """The validator also judges the whole set at save time: its issues come back as a 422."""
    _, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    from unittest import mock

    with mock.patch.object(
        modification,
        "propose_modification",
        side_effect=modification.PlanChangeRejected([ValidationIssue("session_length", "x")]),
    ):
        r = propose(api, h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "plan_change_invalid"
    assert r.json()["detail"]["issues"][0]["code"] == "session_length"


# --- wording ------------------------------------------------------------------------------------

CLAIMS = re.compile(
    r"\b(stronger|strength|fitter|fitness|muscle|fat|weight|leaner|gain(?:s|ed)?|improv\w*|"
    r"progress(?:ed)? in|better shape|result(?:s)?|transform\w*|burn\w*|tone[ds]?)\b",
    re.IGNORECASE,
)


def test_copy_describes_recorded_activity_only(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    for _ in range(2):
        do_session(api, h, plan, 0, {SQUAT: sets(3, reps=10, perceived_difficulty=9)})
    do_session(api, h, plan, 2, {BRIDGE: sets(3, reps=10)})
    do_session(api, h, plan, 2, {BRIDGE: sets(3, reps=10)})
    body = suggestions(api, h)
    assert len(body["suggestions"]) >= 2
    texts = [s["summary"] for s in body["suggestions"]]
    proposal = propose(api, h).json()
    texts.append(proposal["reason"])
    for text in texts:
        assert not CLAIMS.search(text), text
        assert medical_term_in(text) is None, text
        assert "recorded" in text.lower() or "rated" in text.lower() or "reported" in text.lower()


# --- the existing guards still hold -------------------------------------------------------------


def test_a_rule_cannot_apply_a_change_itself(api: TestClient, db: Session) -> None:
    sub, h, plan = planned_member(api)
    two_full_mondays(api, h, plan)
    propose(api, h)
    rows = db.scalars(
        select(TrainingPlanRecord).where(TrainingPlanRecord.source == PlanSource.adjustment_rule)
    ).all()
    assert [r.status for r in rows if r.user_id == sub] == [PlanStatus.proposed]
    assert db.scalar(select(func.count()).select_from(WorkoutSession)) is not None


def test_each_member_gets_their_own_key(api: TestClient, db: Session) -> None:
    _, a, plan_a = planned_member(api)
    _, b, plan_b = planned_member(api)
    two_full_mondays(api, a, plan_a)
    two_full_mondays(api, b, plan_b)
    assert propose(api, a).status_code == 201
    assert propose(api, b).status_code == 201
    stranger = bearer(uuid.uuid4())
    assert propose(api, stranger).status_code == 409


def test_logs_carry_ids_and_counts_never_notes_or_summaries(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _, h, plan = planned_member(api)
    for _ in range(2):
        do_session(api, h, plan, 0, {SQUAT: [{"reps": 10, "note": "PRIVATE-NOTE-4711"}] * 3})
    caplog.set_level(logging.INFO)
    api.get(PROGRESS, headers=h)
    suggestions(api, h)
    assert propose(api, h).status_code == 201
    logged = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "PRIVATE-NOTE-4711" not in logged
    assert "progress.adjustments_proposed" in logged and "progress.viewed" in logged
    assert "Proposed:" not in logged  # the suggestion copy is never logged
