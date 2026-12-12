"""GET /progress (FR-10, blueprint §7): consistency, completion and per-exercise totals over time,
built from what the member recorded (`performance_records` and their sessions).

Everything is the caller's own: there is no id to ask for, and another member's sessions never
appear. The view describes recorded activity only."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import WorkoutSession
from tests.auth_helpers import bearer
from tests.db.progress_helpers import (
    BRIDGE,
    PLANK,
    PROGRESS,
    SQUAT,
    do_session,
    full_day,
    planned_member,
    sets,
)
from tests.db.session_helpers import SESSIONS, event, member, rep, send, set_completed, shown


def get(api: TestClient, headers: dict[str, str], weeks: int | None = None) -> Any:
    params = {} if weeks is None else {"weeks": weeks}
    return api.get(PROGRESS, headers=headers, params=params)


def by_exercise(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["exercise_id"]: e for e in body["exercises"]}


# --- authorization: denial first ----------------------------------------------------------------


def test_anonymous_is_401(api: TestClient) -> None:
    assert api.get(PROGRESS).status_code == 401


def test_another_member_sees_none_of_my_recorded_sessions(api: TestClient) -> None:
    _, mine, plan = planned_member(api)
    full_day(api, mine, plan)
    full_day(api, mine, plan, 1)
    _, other, _ = planned_member(api)

    theirs = get(api, other).json()
    assert theirs["consistency"]["sessions_completed"] == 0
    assert theirs["completion"] == {
        "sessions_started": 0,
        "sessions_completed": 0,
        "exercises_recorded": 0,
        "exercises_skipped": 0,
    }
    assert theirs["exercises"] == []
    # and mine is intact
    assert get(api, mine).json()["consistency"]["sessions_completed"] == 2


def test_a_user_who_never_set_up_anything_gets_an_empty_view_not_someone_elses(
    api: TestClient,
) -> None:
    _, mine, plan = planned_member(api)
    full_day(api, mine, plan)
    stranger = bearer(uuid.uuid4())
    body = get(api, stranger).json()
    assert body["exercises"] == [] and body["consistency"]["target_days_per_week"] is None


# --- empty and shape ----------------------------------------------------------------------------


def test_a_new_member_has_an_empty_view_with_every_week_listed(api: TestClient) -> None:
    h = member(api)
    r = get(api, h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["weeks"] == 8
    weeks = body["consistency"]["weeks_detail"]
    assert len(weeks) == 8 and all(w["sessions_completed"] == 0 for w in weeks)
    assert [w["week_start"] for w in weeks] == sorted(w["week_start"] for w in weeks)
    # weeks start on Mondays
    assert all(datetime.fromisoformat(w["week_start"]).weekday() == 0 for w in weeks)
    assert body["consistency"]["sessions_completed"] == 0
    assert body["consistency"]["target_days_per_week"] is None
    assert body["consistency"]["weeks_at_target"] is None
    assert body["exercises"] == []


def test_weeks_is_validated(api: TestClient) -> None:
    h = member(api)
    for bad in (0, 27, -1):
        assert get(api, h, bad).status_code == 422
    assert len(get(api, h, 1).json()["consistency"]["weeks_detail"]) == 1
    assert len(get(api, h, 26).json()["consistency"]["weeks_detail"]) == 26


# --- what is counted ----------------------------------------------------------------------------


def test_completed_sessions_feed_consistency_completion_and_per_exercise_totals(
    api: TestClient,
) -> None:
    _, h, plan = planned_member(api)
    first = full_day(api, h, plan, 0)
    second = do_session(
        api,
        h,
        plan,
        1,
        {SQUAT: sets(2, reps=8, perceived_difficulty=7)},
        skip=(PLANK,),
    )

    body = get(api, h).json()
    consistency = body["consistency"]
    assert consistency["sessions_completed"] == 2
    assert consistency["active_days"] == 1  # both today
    assert consistency["target_days_per_week"] == 3
    assert consistency["weeks_detail"][-1]["sessions_completed"] == 2
    assert consistency["weeks_at_target"] == 0  # 2 of 3 days this week
    assert body["completion"] == {
        "sessions_started": 2,
        "sessions_completed": 2,
        "exercises_recorded": 4,
        "exercises_skipped": 1,
    }

    squat = by_exercise(body)[SQUAT]
    assert (squat["sessions_done"], squat["sessions_skipped"]) == (2, 0)
    assert (squat["total_sets"], squat["total_reps"], squat["total_duration_s"]) == (5, 46, 0)
    assert [p["session_id"] for p in squat["points"]] == [first, second]  # oldest first
    assert squat["points"][0]["set_count"] == 3 and squat["points"][0]["total_reps"] == 30
    assert squat["points"][0]["perceived_difficulty"] is None
    assert squat["points"][1]["perceived_difficulty"] == 7
    assert squat["points"][1]["tracked"] is False

    plank = by_exercise(body)[PLANK]
    assert (plank["sessions_done"], plank["sessions_skipped"]) == (1, 1)
    assert plank["total_duration_s"] == 90
    assert plank["points"][1]["skipped"] is True and plank["points"][1]["set_count"] == 0

    # most recently recorded exercise first
    assert body["exercises"][0]["exercise_id"] in (SQUAT, PLANK)
    assert BRIDGE in by_exercise(body)


def test_weeks_at_target_counts_weeks_with_the_plans_number_of_days(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    for day in range(3):  # the plan has 3 days
        full_day(api, h, plan, day)
    consistency = get(api, h).json()["consistency"]
    assert consistency["weeks_at_target"] == 1
    assert consistency["weeks_detail"][-1]["sessions_completed"] == 3


def test_a_started_but_unfinished_session_counts_as_started_only(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    full_day(api, h, plan)
    r = api.post(SESSIONS, json={"training_plan_id": plan["id"], "plan_day_index": 1}, headers=h)
    assert r.status_code == 201
    body = get(api, h).json()
    assert body["completion"]["sessions_started"] == 2
    assert body["completion"]["sessions_completed"] == 1
    assert body["consistency"]["sessions_completed"] == 1


def test_sessions_outside_the_window_are_left_out(api: TestClient, db: Session) -> None:
    _, h, plan = planned_member(api)
    old = full_day(api, h, plan, 0)
    full_day(api, h, plan, 1)
    long_ago = datetime.now(UTC) - timedelta(weeks=10)
    db.execute(
        update(WorkoutSession)
        .where(WorkoutSession.id == uuid.UUID(old))
        .values(started_at=long_ago, completed_at=long_ago)
    )
    db.flush()

    assert get(api, h, 8).json()["consistency"]["sessions_completed"] == 1
    wide = get(api, h, 12).json()
    assert wide["consistency"]["sessions_completed"] == 2
    # the older session lands in its own week of the longer window
    assert sum(w["sessions_completed"] for w in wide["consistency"]["weeks_detail"]) == 2
    assert wide["consistency"]["weeks_detail"][0]["sessions_completed"] == 0


def test_cue_counts_are_the_cues_that_were_shown_by_rule(api: TestClient) -> None:
    h = member(api)
    sid = api.post(SESSIONS, json={}, headers=h).json()["id"]
    batch = [
        rep(sid, 0, 0),
        shown(sid, angle=112.0),
        shown(sid, angle=118.0),
        set_completed(sid, 0, 1),
        event("set_logged", sid, exercise_id=PLANK, set_index=0, duration_s=30),
    ]
    assert send(api, h, sid, batch).status_code == 200
    assert api.post(f"{SESSIONS}/{sid}/complete", json={}, headers=h).status_code == 200

    squat = by_exercise(get(api, h).json())[SQUAT]
    assert squat["cue_count"] == 2
    assert squat["cue_counts"] == {"squat.depth.shallow": 2}
    assert squat["points"][0]["cue_count"] == 2
    assert squat["points"][0]["tracked"] is True
    assert by_exercise(get(api, h).json())[PLANK]["cue_counts"] == {}


def test_deleting_a_session_removes_it_from_the_view(api: TestClient) -> None:
    _, h, plan = planned_member(api)
    sid = full_day(api, h, plan)
    full_day(api, h, plan, 1)
    assert api.delete(f"{SESSIONS}/{sid}", headers=h).status_code == 204
    body = get(api, h).json()
    assert body["consistency"]["sessions_completed"] == 1
    assert sid not in [p["session_id"] for e in body["exercises"] for p in e["points"]]
