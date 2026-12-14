"""Migration 0011 (M5 S1, ADR-0016): join codes, membership display names and sharing consent,
trainer assignments, the append-only audit trail, escalations and the `trainer` plan source."""

import re
import uuid

import pytest
from alembic import command
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Escalation,
    EscalationSource,
    EscalationStatus,
    Gym,
    PlanSource,
    TrainerAssignment,
    UserRole,
    generate_join_code,
)
from app.models.gym import JOIN_CODE_PATTERN
from app.repositories import gym_operations as repo
from tests.conftest import alembic_config
from tests.db.gym_helpers import NOW, assign, gym, join, user
from tests.db.plan_helpers import seed_plan

NEW_TABLES = {"trainer_assignments", "audit_events", "escalations"}


def _fails(db: Session, statement: str, **params: object) -> bool:
    try:
        with db.begin_nested():
            db.execute(text(statement), params)
    except (IntegrityError, DataError):  # constraint, or too long for the column
        return True
    return False


def test_0011_round_trips_and_backfills_join_codes(db_url: str) -> None:
    cfg = alembic_config(db_url)
    eng = create_engine(db_url)
    gym_id, user_id = uuid.uuid4(), uuid.uuid4()
    try:
        command.downgrade(cfg, "0010")
        with eng.connect() as conn:
            tables = set(
                conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
            )
            assert not tables & NEW_TABLES
            gym_columns = set(
                conn.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'gyms'"
                    )
                )
            )
            assert "join_code" not in gym_columns
        with eng.begin() as conn:  # a gym that exists before the upgrade
            conn.execute(text("INSERT INTO gyms (id, name) VALUES (:g, 'Old Gym')"), {"g": gym_id})
            conn.execute(text("INSERT INTO users (id) VALUES (:u)"), {"u": user_id})
            conn.execute(
                text("INSERT INTO gym_memberships (gym_id, user_id) VALUES (:g, :u)"),
                {"g": gym_id, "u": user_id},
            )
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            code = conn.scalar(text("SELECT join_code FROM gyms WHERE id = :g"), {"g": gym_id})
            legacy = conn.execute(
                text(
                    "SELECT display_name, sharing_consented_at FROM gym_memberships "
                    "WHERE gym_id = :g"
                ),
                {"g": gym_id},
            ).one()
            rls = dict(
                conn.execute(
                    text(
                        "SELECT relname, relrowsecurity FROM pg_class "
                        "WHERE relname IN ('trainer_assignments', 'audit_events', 'escalations')"
                    )
                ).all()
            )
        assert code and re.match(JOIN_CODE_PATTERN, code)
        assert tuple(legacy) == (None, None)  # legacy memberships: no name, no trainer access
        assert rls == dict.fromkeys(NEW_TABLES, True)
    finally:
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM gyms WHERE id = :g"), {"g": gym_id})
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
        eng.dispose()
        command.upgrade(cfg, "head")


def test_downgrade_keeps_trainer_versions_and_says_who_made_them(db_url: str) -> None:
    cfg = alembic_config(db_url)
    eng = create_engine(db_url)
    user_id = uuid.uuid4()
    try:
        with Session(eng) as db:
            plan = seed_plan(db, user_id)
            db.execute(
                text(
                    "INSERT INTO training_plans (user_id, version, status, idempotency_key, "
                    "prompt_version, provider, model, source, reason, parent_plan_id) VALUES "
                    "(:u, 2, 'superseded', 'trainer-key-xxxxxx', 'modification-v1', 'none', "
                    "'none', 'trainer', 'Coach change', :p)"
                ),
                {"u": user_id, "p": plan.id},
            )
            db.commit()
        command.downgrade(cfg, "0010")
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT source, generation_metadata FROM training_plans "
                    "WHERE user_id = :u AND version = 2"
                ),
                {"u": user_id},
            ).one()
        assert row.source == "member_modification"
        assert row.generation_metadata["source_before_downgrade"] == "trainer"
    finally:
        command.upgrade(cfg, "head")
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
        eng.dispose()


def test_plan_source_accepts_trainer(db: Session) -> None:
    plan = seed_plan(db, uuid.uuid4())
    assert not _fails(
        db,
        "INSERT INTO training_plans (user_id, version, status, idempotency_key, prompt_version, "
        "provider, model, source, reason, parent_plan_id) VALUES (:u, 2, 'superseded', "
        "'trainer-key-yyyyyy', 'modification-v1', 'none', 'none', 'trainer', 'x', :p)",
        u=plan.user_id,
        p=plan.id,
    )
    assert PlanSource.trainer.value == "trainer"


# --- gyms and memberships -----------------------------------------------------------------------


def test_join_codes_are_random_unique_and_well_formed(db: Session) -> None:
    codes = {generate_join_code() for _ in range(200)}
    assert len(codes) == 200 and all(re.match(JOIN_CODE_PATTERN, c) for c in codes)
    first = gym(db, "One")
    assert re.match(JOIN_CODE_PATTERN, first.join_code)
    assert repo.get_gym_by_join_code(db, first.join_code) is first
    db.add(Gym(name="Two", join_code=first.join_code))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.flush()


@pytest.mark.parametrize("code", ["short", "ABCDEFGHIJ", "abcdefghjk", "ABCDE0GHJK", "ABCDEFGHJKM"])
def test_a_malformed_join_code_is_refused(db: Session, code: str) -> None:
    assert _fails(db, "INSERT INTO gyms (name, join_code) VALUES ('x', :c)", c=code)


@pytest.mark.parametrize("name", ["", "   ", "x" * 41])
def test_a_display_name_is_1_to_40_characters(db: Session, name: str) -> None:
    g, who = gym(db), user(db)
    assert _fails(
        db,
        "INSERT INTO gym_memberships (gym_id, user_id, display_name) VALUES (:g, :u, :n)",
        g=g.id,
        u=who.id,
        n=name,
    )


# --- trainer assignments ------------------------------------------------------------------------


def test_one_active_assignment_per_member_and_gym(db: Session) -> None:
    g = gym(db)
    first, second, member = user(db, UserRole.trainer), user(db, UserRole.trainer), user(db)
    for who in (first, second, member):
        join(db, g.id, who)
    assign(db, g.id, first, member, ended=True)
    assign(db, g.id, first, member)
    db.add(TrainerAssignment(gym_id=g.id, trainer_id=second.id, member_id=member.id))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.flush()


def test_both_people_of_an_assignment_must_belong_to_the_gym(db: Session) -> None:
    g, other = gym(db), gym(db, "Other")
    trainer, member = user(db, UserRole.trainer), user(db)
    join(db, g.id, member)
    join(db, other.id, trainer)  # trainer is in another gym
    sql = "INSERT INTO trainer_assignments (gym_id, trainer_id, member_id) VALUES (:g, :t, :m)"
    assert _fails(db, sql, g=g.id, t=trainer.id, m=member.id)
    join(db, g.id, trainer)
    assert _fails(db, sql, g=g.id, t=member.id, m=member.id)  # not self
    assert not _fails(db, sql, g=g.id, t=trainer.id, m=member.id)


# --- escalations --------------------------------------------------------------------------------


def _escalation_world(db: Session) -> tuple[uuid.UUID, uuid.UUID]:
    g, member = gym(db), user(db)
    join(db, g.id, member)
    return g.id, member.id


def test_one_unresolved_member_request_per_member(db: Session) -> None:
    gym_id, member_id = _escalation_world(db)
    first = repo.add_escalation(
        db,
        gym_id=gym_id,
        member_id=member_id,
        source=EscalationSource.member_request,
        reason_code="plan_review",
        note="Could you look at my Mondays?",
    )
    for status in (EscalationStatus.open, EscalationStatus.acknowledged):
        first.status = status
        db.flush()
        with pytest.raises(IntegrityError), db.begin_nested():
            repo.add_escalation(
                db,
                gym_id=gym_id,
                member_id=member_id,
                source=EscalationSource.member_request,
                reason_code="plan_review",
            )
    # other sources are not limited, and a resolved request makes room for a new one
    repo.add_escalation(
        db,
        gym_id=gym_id,
        member_id=member_id,
        source=EscalationSource.plan_needs_review,
        reason_code="medical_wording",
    )
    first.status = EscalationStatus.resolved
    first.resolution_code = "answered"
    first.resolved_at = NOW
    db.flush()
    assert repo.unresolved_member_request(db, gym_id, member_id) is None
    again = repo.add_escalation(
        db,
        gym_id=gym_id,
        member_id=member_id,
        source=EscalationSource.member_request,
        reason_code="plan_review",
    )
    assert repo.unresolved_member_request(db, gym_id, member_id) is again


def test_a_resolution_is_complete_or_absent(db: Session) -> None:
    gym_id, member_id = _escalation_world(db)
    insert = (
        "INSERT INTO escalations (gym_id, member_id, source, reason_code, status, "
        "resolution_code, resolution_note, resolved_at, note) "
        "VALUES (:g, :m, 'trainer', 'form_check', :s, :c, :rn, :at, :n)"
    )
    base = {"g": gym_id, "m": member_id, "s": "open", "c": None, "rn": None, "at": None, "n": None}
    assert _fails(db, insert, **{**base, "s": "resolved"})  # no time, no code
    assert _fails(db, insert, **{**base, "s": "resolved", "at": NOW})  # no code
    assert _fails(db, insert, **{**base, "rn": "fixed"})  # note without resolution
    assert _fails(db, insert, **{**base, "n": "x" * 281})
    assert _fails(db, insert, **{**base, "n": "  "})
    assert _fails(db, insert, **{**base, "c": "Not A Code", "s": "resolved", "at": NOW})
    assert not _fails(db, insert, **{**base, "s": "resolved", "at": NOW, "c": "plan_changed"})


def test_leaving_the_gym_removes_the_members_escalations(db: Session) -> None:
    gym_id, member_id = _escalation_world(db)
    plan = seed_plan(db, member_id)
    escalation = repo.add_escalation(
        db,
        gym_id=gym_id,
        member_id=member_id,
        source=EscalationSource.member_request,
        reason_code="plan_review",
        note="private words",
        plan_id=plan.id,
    )
    membership = repo.get_membership(db, gym_id, member_id)
    db.delete(membership)
    db.flush()
    db.expunge(escalation)
    assert db.get(Escalation, escalation.id) is None
    assert db.scalars(select(Escalation).where(Escalation.member_id == member_id)).all() == []


def test_an_escalation_needs_the_member_to_belong_to_the_gym(db: Session) -> None:
    g, stranger = gym(db), user(db)
    assert _fails(
        db,
        "INSERT INTO escalations (gym_id, member_id, source, reason_code) "
        "VALUES (:g, :m, 'member_request', 'plan_review')",
        g=g.id,
        m=stranger.id,
    )
