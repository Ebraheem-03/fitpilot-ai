"""M5 S0 (NFR-Portability, FR-13): `/health/ready` is 200 only when the DB answers and its Alembic
revision is the code's head. Each test runs in the rolled-back per-test transaction, so moving or
dropping `alembic_version` here never leaks into other tests."""

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session


def test_ready_when_db_is_at_head(api: TestClient) -> None:
    r = api.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "migrations": "head"}


def test_not_ready_when_db_is_behind_head(api: TestClient, db: Session) -> None:
    db.execute(text("UPDATE alembic_version SET version_num = '0009'"))
    r = api.get("/health/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "reason": "migrations_not_at_head"}


def test_not_ready_when_db_was_never_migrated(api: TestClient, db: Session) -> None:
    db.execute(text("DROP TABLE alembic_version"))
    r = api.get("/health/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "reason": "migrations_not_at_head"}
