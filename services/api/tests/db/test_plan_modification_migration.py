"""Migration 0009 (M4 S5): plan versions say who made them, why, and what changed; proposals."""

import uuid

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import PlanSource, PlanStatus, User, WorkoutSession
from tests.conftest import alembic_config
from tests.db.plan_helpers import seed_plan

INSERT = (
    "INSERT INTO training_plans (user_id, version, status, idempotency_key, prompt_version, "
    "provider, model, source, decided_at, parent_plan_id) "
    "VALUES (:u, :v, :s, :k, 'modification-v1', 'none', 'none', :src, :d, :p)"
)


def _violates(db: Session, **params: object) -> bool:
    values = {"d": None, "p": None, "src": "member_modification", **params}
    try:
        with db.begin_nested():
            db.execute(text(INSERT), values)
    except IntegrityError:
        return True
    return False


def _user(db: Session) -> uuid.UUID:
    user = uuid.uuid4()
    db.add(User(id=user))
    db.flush()
    return user


def test_0009_round_trips_and_drops_rows_the_old_schema_cannot_hold(db_url: str) -> None:
    cfg = alembic_config(db_url)
    eng = create_engine(db_url)
    user = uuid.uuid4()
    try:
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO users (id) VALUES (:u)"), {"u": user})
            for version, status in ((1, "active"), (2, "proposed"), (3, "declined")):
                conn.execute(
                    text(INSERT),
                    {
                        "u": user,
                        "v": version,
                        "s": status,
                        "k": f"key-{version}-xxxxxxxx",
                        "src": "member_modification",
                        "d": None if status != "declined" else "2026-12-12T10:00:00+00:00",
                        "p": None,
                    },
                )
        command.downgrade(cfg, "0008")
        with eng.connect() as conn:
            left = conn.execute(
                text("SELECT version, status FROM training_plans WHERE user_id = :u"), {"u": user}
            ).all()
            columns = set(
                conn.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'training_plans'"
                    )
                )
            )
        assert left == [(1, "active")]  # proposals and declined versions have no meaning before
        assert not columns & {"source", "reason", "parent_plan_id", "changes", "decided_at"}
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            source = conn.scalar(
                text("SELECT source FROM training_plans WHERE user_id = :u"), {"u": user}
            )
        assert source == "generated"  # existing versions are generated ones
    finally:
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})
        eng.dispose()
        command.upgrade(cfg, "head")


def test_one_proposal_pending_per_member(db: Session) -> None:
    user = _user(db)
    assert not _violates(db, u=user, v=1, s="proposed", k="key-a-xxxxxxxx")
    assert _violates(db, u=user, v=2, s="proposed", k="key-b-xxxxxxxx")
    # decided or expired ones are history, any number
    assert not _violates(
        db, u=user, v=3, s="declined", k="key-c-xxxxxxxx", d="2026-12-12T10:00:00+00:00"
    )
    assert not _violates(db, u=user, v=4, s="expired", k="key-d-xxxxxxxx")
    assert not _violates(db, u=_user(db), v=1, s="proposed", k="key-a-xxxxxxxx")  # other member


def test_a_generated_plan_is_never_a_proposal(db: Session) -> None:
    user = _user(db)
    for status in ("proposed", "declined", "expired"):
        assert _violates(
            db,
            u=user,
            v=1,
            s=status,
            k="key-e-xxxxxxxx",
            src="generated",
            d="2026-12-12T10:00:00+00:00",
        )


def test_declined_needs_a_decision_time_and_values_are_checked(db: Session) -> None:
    user = _user(db)
    assert _violates(db, u=user, v=1, s="declined", k="key-f-xxxxxxxx")
    assert _violates(db, u=user, v=1, s="shrugged", k="key-g-xxxxxxxx")
    assert _violates(db, u=user, v=1, s="proposed", k="key-h-xxxxxxxx", src="somebody")


def test_deleting_a_member_removes_the_whole_chain_of_versions(db: Session) -> None:
    user = uuid.uuid4()
    parent = seed_plan(db, user, status=PlanStatus.superseded)
    child = seed_plan(db, user)
    child.parent_plan_id = parent.id
    child.source = PlanSource.member_modification
    db.add(WorkoutSession(user_id=user, training_plan_id=parent.id, plan_day_index=0))
    db.flush()
    db.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})
    left = db.execute(
        text("SELECT count(*) FROM training_plans WHERE user_id = :u"), {"u": user}
    ).scalar()
    assert left == 0


def test_deleting_a_parent_clears_the_pointer_not_the_child(db: Session) -> None:
    user = uuid.uuid4()
    parent = seed_plan(db, user, status=PlanStatus.superseded)
    child = seed_plan(db, user)
    child.parent_plan_id = parent.id
    db.flush()
    db.execute(text("DELETE FROM training_plans WHERE id = :p"), {"p": parent.id})
    db.expire_all()
    assert child.parent_plan_id is None


def test_parent_pointer_is_indexed(connection: Connection) -> None:
    columns = set(
        connection.scalars(
            text(
                "SELECT a.attname FROM pg_index i "
                "JOIN pg_class t ON t.oid = i.indrelid "
                "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0] "
                "WHERE t.relname = 'training_plans'"
            )
        )
    )
    assert {"user_id", "parent_plan_id"} <= columns


@pytest.mark.parametrize("table", ["training_plans"])
def test_still_row_level_secured(connection: Connection, table: str) -> None:
    assert connection.scalar(
        text("SELECT relrowsecurity FROM pg_class WHERE relname = :t"), {"t": table}
    )
