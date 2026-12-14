"""M5 S8 (FR-11, FR-13; ADR-0007, ADR-0016): the owner makes his own account platform admin on the
hosted database with a script, never by editing rows in a dashboard. Audited, idempotent, refuses
gym staff and unknown ids, and refuses hosted environments without `--allow-hosted`."""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AuditActorRole, AuditEvent, User, UserRole
from app.scripts import grant_platform_admin as cli
from app.services.gym_operations.platform_admin import grant_platform_admin
from tests.db.gym_helpers import user


def _events(db: Session, target: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.target_id == target)))


def test_a_member_becomes_platform_admin_and_it_is_audited(db: Session) -> None:
    someone = user(db, UserRole.member)
    assert grant_platform_admin(db, someone.id) is True
    assert someone.role is UserRole.platform_admin
    [event] = _events(db, someone.id)
    assert event.action == "user.role_changed"
    assert event.actor_role is AuditActorRole.system
    assert event.gym_id is None
    assert event.details == {
        "via": "script",
        "from_role": "member",
        "to_role": "platform_admin",
    }


def test_granting_twice_changes_nothing(db: Session) -> None:
    someone = user(db, UserRole.member)
    grant_platform_admin(db, someone.id)
    assert grant_platform_admin(db, someone.id) is False
    assert len(_events(db, someone.id)) == 1


@pytest.mark.parametrize("role", [UserRole.trainer, UserRole.gym_admin])
def test_gym_staff_are_refused(db: Session, role: UserRole) -> None:
    staff = user(db, role)
    with pytest.raises(ValueError, match="separate account"):
        grant_platform_admin(db, staff.id)
    assert staff.role is role and _events(db, staff.id) == []


def test_an_id_that_never_signed_in_is_refused(db: Session) -> None:
    ghost = uuid.uuid4()
    with pytest.raises(ValueError, match="sign in"):
        grant_platform_admin(db, ghost)
    assert db.get(User, ghost) is None


def test_the_cli_refuses_hosted_environments_without_the_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(fitpilot_env="production", llm_provider="groq")
    )

    def no_db() -> None:
        raise AssertionError("must not touch the database")

    monkeypatch.setattr("app.core.db.get_db", no_db)
    assert cli.main(["--user", str(uuid.uuid4())]) == 2
    assert "refusing" in capsys.readouterr().err


LEAKY = (
    "connection to server at aws-0-eu-west-1.pooler.supabase.com, user postgres.secretref failed"
)


@pytest.mark.parametrize("fail_at", ["session", "grant"])
def test_the_cli_prints_only_the_exception_type_on_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fail_at: str
) -> None:
    """The hosted-admin workflow's log is public: a database error can name the pooler host and
    user, so the script prints the exception type only (like migrate_hosted)."""
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr(cli, "get_settings", lambda: Settings(fitpilot_env="local"))

    class FakeDb:
        def commit(self) -> None: ...
        def rollback(self) -> None: ...

    def fake_get_db() -> Iterator[FakeDb]:
        if fail_at == "session":
            raise OperationalError("SELECT 1", {}, Exception(LEAKY))
        yield FakeDb()

    def failing_grant(db: object, user_id: uuid.UUID) -> bool:
        raise OperationalError("SELECT 1", {}, Exception(LEAKY))

    monkeypatch.setattr("app.core.db.get_db", fake_get_db)
    monkeypatch.setattr(cli, "grant_platform_admin", failing_grant)
    assert cli.main(["--user", str(uuid.uuid4())]) == 1
    out = capsys.readouterr()
    assert "OperationalError" in out.err
    assert "pooler" not in out.err + out.out and "secretref" not in out.err + out.out
