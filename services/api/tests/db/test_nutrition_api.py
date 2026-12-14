"""M4 S7: nutrition preferences and meal plans (FR-08, FR-13, ADR-0013). Fake provider only,
synthetic members.

FR-08 acceptance: "Every generated meal plan has a valid structure, uses supported ingredients,
reflects the member's stated preferences, and passes the applicable nutrition-policy checks before
presentation."
"""

import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import JsonFormatter
from app.main import app
from app.models import MealPlanRecord, MemberNutritionProfile
from app.schemas.nutrition import MealPlan
from app.services.llm import FakeProvider, FakeReply, LLMClient, ProviderResponse, get_llm_client
from app.services.nutrition import policy
from app.services.nutrition.data import load_nutrition_data
from app.services.nutrition.fake_planner import build_meal_plan
from app.services.nutrition.inputs import MealInputs
from tests.auth_helpers import bearer
from tests.conftest import alembic_config
from tests.llm_helpers import fake_client

PREFS_URL = "/api/v1/profiles/me/nutrition"
PLANS = "/api/v1/nutrition-plans"
GENERATE = f"{PLANS}/generate"
CURRENT = f"{PLANS}/current"
DATA = load_nutrition_data()
NO = {"medical_condition": False, "pregnant_or_breastfeeding": False, "eating_disorder": False}
PREFS: dict[str, Any] = {
    "dietary_pattern": "vegetarian",
    "allergies": ["peanuts"],
    "excluded_ingredients": ["mushrooms"],
    "budget_level": "moderate",
    "meals_per_day": 3,
    "energy_target_kcal": None,
}


@contextmanager
def llm(*script: ProviderResponse) -> Iterator[tuple[LLMClient, FakeProvider]]:
    client, fake, _ = fake_client(*script)
    app.dependency_overrides[get_llm_client] = lambda: client
    try:
        yield client, fake
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def member(api: TestClient, prefs: dict[str, Any] | None = PREFS) -> tuple[uuid.UUID, Any]:
    sub = uuid.uuid4()
    headers = bearer(sub)
    if prefs is not None:
        r = api.put(PREFS_URL, json=prefs, headers=headers)
        assert r.status_code == 200, r.text
    else:
        api.get("/api/v1/users/me", headers=headers)
    return sub, headers


def generate(
    api: TestClient, headers: dict[str, str], key: str | None = None, **screening: bool
) -> Any:
    return api.post(
        GENERATE,
        json={"screening": {**NO, **screening}},
        headers={**headers, "Idempotency-Key": key or f"meal-{uuid.uuid4()}"},
    )


def rows(db: Session, user_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(MealPlanRecord)
            .where(MealPlanRecord.user_id == user_id)
        )
        or 0
    )


def planned(prefs: dict[str, Any] = PREFS) -> dict[str, Any]:
    i = MealInputs.from_preferences(type("P", (), prefs)())  # type: ignore[arg-type]
    band = i.energy_band
    ids = list(policy.eligible_recipes(DATA, i))
    return build_meal_plan(ids, i.slots, band.min_kcal, band.max_kcal, DATA).model_dump()


def recipe_ids(view: dict[str, Any]) -> set[str]:
    return {m["recipe_id"] for d in view["days"] for m in d["meals"]}


# --- auth, preferences --------------------------------------------------------------------------


def test_anonymous_requests_are_401(api: TestClient) -> None:
    assert api.get(PREFS_URL).status_code == 401
    assert api.put(PREFS_URL, json=PREFS).status_code == 401
    assert api.post(GENERATE, json={"screening": NO}).status_code == 401
    assert api.get(CURRENT).status_code == 401
    assert api.get(PLANS).status_code == 401
    assert api.get(f"{PLANS}/{uuid.uuid4()}").status_code == 401
    assert api.get("/api/v1/nutrition/ingredients").status_code == 401


def test_preferences_round_trip_and_are_stored_as_stated(api: TestClient, db: Session) -> None:
    sub, h = member(api, prefs=None)
    r = api.get(PREFS_URL, headers=h)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "nutrition_preferences_not_found"
    saved = api.put(PREFS_URL, json=PREFS, headers=h)
    assert saved.status_code == 200
    body = api.get(PREFS_URL, headers=h).json()
    assert {k: body[k] for k in PREFS} == PREFS
    row = db.get(MemberNutritionProfile, sub)
    assert row is not None and row.allergies == ["peanuts"]
    # a full replace, not a merge
    api.put(PREFS_URL, json={**PREFS, "allergies": []}, headers=h)
    assert api.get(PREFS_URL, headers=h).json()["allergies"] == []


@pytest.mark.parametrize(
    "change",
    [
        {"excluded_ingredients": ["unicorn_steak"]},
        {"allergies": ["strawberries"]},
        {"meals_per_day": 7},
        {"user_id": str(uuid.uuid4())},  # mass assignment
    ],
)
def test_invalid_preferences_are_422(api: TestClient, change: dict[str, Any]) -> None:
    _, h = member(api, prefs=None)
    r = api.put(PREFS_URL, json={**PREFS, **change}, headers=h)
    assert r.status_code == 422
    assert api.get(PREFS_URL, headers=h).status_code == 404


def test_another_member_never_sees_my_preferences(api: TestClient) -> None:
    _, mine = member(api)
    _, other = member(api, prefs=None)
    assert api.get(PREFS_URL, headers=other).status_code == 404
    api.put(PREFS_URL, json={**PREFS, "allergies": ["milk"]}, headers=other)
    assert api.get(PREFS_URL, headers=mine).json()["allergies"] == ["peanuts"]


def test_ingredients_lists_the_approved_table(api: TestClient) -> None:
    _, h = member(api, prefs=None)
    body = api.get("/api/v1/nutrition/ingredients", headers=h).json()
    assert len(body) == len(DATA.ingredients) and body[0]["fdc_id"] > 0


# --- generation ---------------------------------------------------------------------------------


def test_preferences_are_required(api: TestClient) -> None:
    _, h = member(api, prefs=None)
    with llm() as (_, fake):
        r = generate(api, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nutrition_preferences_required"
    assert fake.calls == []


@pytest.mark.parametrize("key", [None, "short", "x" * 129])
def test_idempotency_key_is_required(api: TestClient, key: str | None) -> None:
    _, h = member(api)
    headers = h if key is None else {**h, "Idempotency-Key": key}
    assert api.post(GENERATE, json={"screening": NO}, headers=headers).status_code == 422


def test_screening_is_required(api: TestClient) -> None:
    _, h = member(api)
    r = api.post(GENERATE, json={}, headers={**h, "Idempotency-Key": "meal-key-0001"})
    assert r.status_code == 422


def test_valid_plan_is_saved_active_and_respects_preferences(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    with llm() as (_, fake):  # the rule-based fake planner answers
        r = generate(api, h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["type"] == "plan"
    plan = body["meal_plan"]
    assert (plan["status"], plan["version"], plan["prompt_version"]) == ("active", 1, "meal-v1")
    view = plan["plan"]
    assert [d["day_of_week"] for d in view["days"]][:2] == ["monday", "tuesday"]
    assert all(len(d["meals"]) == 3 for d in view["days"])
    for rid in recipe_ids(view):
        facts = DATA.recipes[rid]
        assert "peanuts" not in facts.allergens  # allergen excluded
        assert "mushrooms" not in facts.ingredient_ids  # exclusion respected
        assert "vegetarian" in facts.diet_tags  # pattern respected
    # every number is a range; the grocery list and assumptions come with it
    meal = view["days"][0]["meals"][0]
    assert meal["energy_kcal"]["min"] < meal["energy_kcal"]["max"]
    assert view["grocery_list"] and view["assumptions"][-1].endswith(
        "not medical or dietary advice."
    )
    assert len(fake.calls) == 1
    # the model never saw the allergy or the exclusion
    sent = json.dumps([m["content"] for m in fake.calls[0].messages]).lower()
    assert "peanut" not in sent and "mushroom" not in sent
    assert api.get(CURRENT, headers=h).json() == plan
    row = db.get(MealPlanRecord, uuid.UUID(plan["id"]))
    assert row is not None and row.user_id == sub
    meta = row.generation_metadata
    assert meta["inputs"]["allergy_count"] == 1 and "allergies" not in meta["inputs"]
    assert "peanut" not in json.dumps(meta)


def test_unapproved_recipe_is_repaired(api: TestClient, db: Session) -> None:
    _, h = member(api)
    bad = planned()
    bad["days"][0]["meals"][1]["recipe_id"] = "deep_fried_mars_bar"
    with llm(FakeReply.ok(bad)) as (_, fake):
        r = generate(api, h)
    assert r.status_code == 201 and r.json()["meal_plan"]["status"] == "active"
    assert len(fake.calls) == 2
    row = db.get(MealPlanRecord, uuid.UUID(r.json()["meal_plan"]["id"]))
    assert row is not None and row.generation_metadata["result"] == "repaired"
    assert "deep_fried_mars_bar" not in recipe_ids(r.json()["meal_plan"]["plan"])


def _escalate(api: TestClient, h: dict[str, str], bad: dict[str, Any]) -> Any:
    with llm(FakeReply.ok(bad), FakeReply.ok(bad)) as (_, fake):
        r = generate(api, h)
    assert len(fake.calls) == 2
    return r


def test_unapproved_recipe_twice_needs_review_and_is_never_shown(
    api: TestClient, db: Session
) -> None:
    _, h = member(api)
    bad = planned()
    bad["days"][0]["meals"][1]["recipe_id"] = "deep_fried_mars_bar"
    r = _escalate(api, h, bad)
    assert r.status_code == 202
    plan = r.json()["meal_plan"]
    assert plan["status"] == "needs_review" and plan["plan"] is None
    assert "recipe" in {i["code"] for i in plan["validation_issues"]}
    assert api.get(CURRENT, headers=h).status_code == 404
    row = db.get(MealPlanRecord, uuid.UUID(plan["id"]))
    assert row is not None and row.presentation is None and row.draft is not None


def test_a_recipe_with_a_listed_allergen_is_rejected(api: TestClient) -> None:
    _, h = member(api)  # allergic to peanuts
    bad = planned()
    bad["days"][0]["meals"][0]["recipe_id"] = "peanut_banana_porridge"
    issues = _escalate(api, h, bad).json()["meal_plan"]["validation_issues"]
    assert {
        "code": "allergen",
        "message": "monday breakfast peanut_banana_porridge: contains an allergen the member "
        "listed; use another recipe",
    } in issues


@pytest.mark.parametrize(
    ("screening", "reason"),
    [
        ({"medical_condition": True}, "medical_condition"),
        ({"pregnant_or_breastfeeding": True}, "pregnancy"),
        ({"eating_disorder": True}, "eating_disorder"),
    ],
)
def test_screening_refers_to_a_professional_without_a_plan(
    api: TestClient,
    db: Session,
    caplog: pytest.LogCaptureFixture,
    screening: dict[str, bool],
    reason: str,
) -> None:
    caplog.set_level(logging.INFO)
    sub, h = member(api)
    with llm() as (_, fake):
        r = generate(api, h, **screening)
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "referral" and body["reasons"] == [reason]
    assert "qualified professional" in body["message"]
    assert fake.calls == [] and rows(db, sub) == 0
    logged = "\n".join(JsonFormatter().format(x) for x in caplog.records if x.name != "httpx")
    assert reason not in logged and "screening" not in logged
    # a referral is not logged at all (it is only counted), so no record says one happened
    assert "referred" not in logged and "referral" not in logged


@pytest.mark.parametrize("target", [1000, 4000])
def test_energy_target_outside_safe_bounds_is_referred(
    api: TestClient, db: Session, target: int
) -> None:
    sub, h = member(api, prefs={**PREFS, "energy_target_kcal": target})
    with llm() as (_, fake):
        r = generate(api, h)
    assert r.json()["reasons"] == ["energy_target_out_of_range"]
    assert fake.calls == [] and rows(db, sub) == 0


def test_restrictions_no_recipe_can_cover_are_referred(api: TestClient) -> None:
    prefs = {
        **PREFS,
        "dietary_pattern": "vegan",
        "allergies": ["soy"],
        "excluded_ingredients": ["millet_cooked"],
    }
    _, h = member(api, prefs=prefs)
    with llm() as (_, fake):
        r = generate(api, h)
    assert r.json()["reasons"] == ["restrictions_unsupported"]
    assert "dietitian" in r.json()["message"] and fake.calls == []


def test_target_energy_is_respected(api: TestClient) -> None:
    _, h = member(api, prefs={**PREFS, "energy_target_kcal": 2000, "meals_per_day": 4})
    with llm():
        view = generate(api, h).json()["meal_plan"]["plan"]
    assert view["energy_basis"] == {"kind": "target", "min_kcal": 1800, "max_kcal": 2200}
    for day in view["days"]:
        point = sum(
            DATA.recipes[m["recipe_id"]].per_serving.energy_kcal * m["servings"]
            for m in day["meals"]
        )
        assert 1800 <= point <= 2200


# --- idempotency, versions, limits ----------------------------------------------------------------


def test_same_key_replays_without_a_second_call(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    with llm() as (_, fake):
        first = generate(api, h, key="meal-key-0001")
        again = generate(api, h, key="meal-key-0001")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json() == first.json()
    assert len(fake.calls) == 1 and rows(db, sub) == 1


def test_regenerating_supersedes_and_keeps_history(api: TestClient) -> None:
    _, h = member(api)
    with llm():
        v1 = generate(api, h).json()["meal_plan"]
        v2 = generate(api, h).json()["meal_plan"]
    listed = api.get(PLANS, headers=h).json()
    assert [(p["version"], p["status"]) for p in listed] == [(2, "active"), (1, "superseded")]
    assert api.get(CURRENT, headers=h).json()["id"] == v2["id"]
    old = api.get(f"{PLANS}/{v1['id']}", headers=h).json()
    assert old["plan"] == v1["plan"]  # the snapshot is kept


def test_the_sixth_generation_in_a_day_is_429(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    with llm() as (_, fake):
        for i in range(5):
            assert generate(api, h, key=f"meal-key-000{i}").status_code == 201
        r = generate(api, h, key="meal-key-0005")
        assert len(fake.calls) == 5
        assert generate(api, h, key="meal-key-0004").status_code == 200  # a replay still works
    assert r.status_code == 429 and r.json()["detail"]["code"] == "meal_plan_limit_reached"
    assert int(r.headers["retry-after"]) > 0 and rows(db, sub) == 5


def test_generation_in_progress_is_409(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    db.execute(
        text(
            "INSERT INTO meal_plan_generation_claims (user_id, idempotency_key) "
            "VALUES (:u, 'other-key-0001')"
        ),
        {"u": sub},
    )
    with llm() as (_, fake):
        r = generate(api, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "generation_in_progress"
    assert fake.calls == []


def test_busy_provider_saves_nothing_and_frees_the_slot(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    with llm(FakeReply.busy(30)):
        r = generate(api, h)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "coach_busy"
    assert r.headers["retry-after"] == "30" and rows(db, sub) == 0
    with llm():
        assert generate(api, h).status_code == 201


def test_logs_carry_no_preferences_or_plan_text(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, h = member(api)
    with llm():
        r = generate(api, h)
    view = r.json()["meal_plan"]["plan"]
    logged = "\n".join(JsonFormatter().format(x) for x in caplog.records if x.name != "httpx")
    assert '"event": "nutrition.generated"' in logged
    for secret in ("peanut", "mushroom", "vegetarian", view["rationale"][:30]):
        assert secret not in logged


# --- authorization --------------------------------------------------------------------------------


def test_another_member_cannot_see_or_reach_a_meal_plan(api: TestClient) -> None:
    _, owner = member(api)
    _, other = member(api)
    with llm():
        mine = generate(api, owner, key="shared-key-0001").json()["meal_plan"]
    r = api.get(f"{PLANS}/{mine['id']}", headers=other)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "meal_plan_not_found"
    assert api.get(CURRENT, headers=other).status_code == 404
    assert api.get(PLANS, headers=other).json() == []
    # the same key is scoped per member
    with llm() as (_, fake):
        theirs = generate(api, other, key="shared-key-0001")
    assert theirs.status_code == 201 and len(fake.calls) == 1
    assert theirs.json()["meal_plan"]["id"] != mine["id"]


# --- the migration ---------------------------------------------------------------------------


def test_0008_round_trips(db_url: str) -> None:
    cfg = alembic_config(db_url)
    command.downgrade(cfg, "0007")
    eng = create_engine(db_url)
    try:
        with eng.connect() as conn:
            tables = set(
                conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
            )
        assert not tables & {
            "member_nutrition_profiles",
            "meal_plans",
            "meal_plan_generation_claims",
        }
        assert "training_plans" in tables
    finally:
        eng.dispose()
        command.upgrade(cfg, "head")


def test_db_invariants(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    with llm():
        generate(api, h)
    row = db.scalar(select(MealPlanRecord).where(MealPlanRecord.user_id == sub))
    assert row is not None
    MealPlan.model_validate(row.draft)

    def violates(sql: str) -> bool:
        try:
            with db.begin_nested():
                db.execute(text(sql), {"u": sub})
        except IntegrityError:
            return True
        return False

    base = (
        "INSERT INTO meal_plans (user_id, version, status, idempotency_key, prompt_version, "
        "provider, model, presentation) VALUES (:u, {v}, '{s}', 'k-{v}', 'meal-v1', 'fake', 'm', "
        "{p})"
    )
    assert violates(base.format(v=2, s="active", p="'{}'::jsonb"))  # a second active plan
    assert violates(base.format(v=3, s="needs_review", p="'{}'::jsonb"))  # review with a view
    assert violates(base.format(v=4, s="superseded", p="NULL"))  # history without a view
    assert not violates(base.format(v=5, s="needs_review", p="NULL"))
    assert violates(
        "UPDATE member_nutrition_profiles SET dietary_pattern = 'carnivore' WHERE user_id = :u"
    )
    assert violates("UPDATE member_nutrition_profiles SET meals_per_day = 6 WHERE user_id = :u")


# --- deleting saved preferences (M5 S7, M4 deferral) -------------------------------------------


def test_member_can_clear_allergies_only(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    r = api.put(PREFS_URL, json={**PREFS, "allergies": []}, headers=h)
    assert r.status_code == 200 and r.json()["allergies"] == []
    row = db.get(MemberNutritionProfile, sub)
    assert row is not None and row.allergies == [] and row.dietary_pattern == "vegetarian"


def test_member_can_delete_the_whole_nutrition_profile(
    api: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    sub, h = member(api)
    with llm():
        assert generate(api, h).status_code == 201
    with caplog.at_level(logging.INFO):
        assert api.delete(PREFS_URL, headers=h).status_code == 204
    assert db.get(MemberNutritionProfile, sub) is None
    assert api.get(PREFS_URL, headers=h).status_code == 404
    # meal plans already made stay; a new one needs preferences again
    assert rows(db, sub) == 1
    with llm() as (_, fake):
        r = generate(api, h)
    assert r.status_code == 409 and fake.calls == []
    # deleting again is fine
    assert api.delete(PREFS_URL, headers=h).status_code == 204
    logged = "\n".join(JsonFormatter().format(rec) for rec in caplog.records)
    assert "nutrition.preferences_deleted" in logged and "peanuts" not in logged


def test_deleting_preferences_touches_only_the_caller(api: TestClient, db: Session) -> None:
    other, _ = member(api)
    _, h = member(api)
    assert api.delete(PREFS_URL, headers=h).status_code == 204
    assert db.get(MemberNutritionProfile, other) is not None
    assert api.delete(PREFS_URL).status_code == 401
