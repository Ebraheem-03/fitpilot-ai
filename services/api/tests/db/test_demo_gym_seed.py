"""M5 S1: the demo gym seed (FR-11). Idempotent, audited, local/CI only."""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AuditActorRole, AuditEvent, Gym, MembershipStatus, User, UserRole
from app.repositories import gym_operations as repo
from app.scripts import seed_demo_gym as cli
from app.services.gym_operations import access
from app.services.gym_operations.demo_seed import DEMO_GYM_NAME, SeedResult, seed_demo_gym
from tests.db.gym_helpers import gym as make_gym
from tests.db.gym_helpers import join, user


def _events(db: Session, gym_id: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.gym_id == gym_id)))


def test_the_seed_builds_a_working_demo_gym_and_audits_it(db: Session) -> None:
    admin, t1, t2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    members = [uuid.uuid4() for _ in range(3)]
    result = seed_demo_gym(
        db, admin_id=admin, trainer_ids=[t1, t2], member_ids=members, member_sharing_consent=True
    )

    gym = db.get(Gym, result.gym_id)
    assert gym is not None and gym.name == DEMO_GYM_NAME and gym.join_code == result.join_code
    roles = {u.id: u.role for u in db.scalars(select(User).where(User.id.in_([admin, t1, t2])))}
    assert roles == {admin: UserRole.gym_admin, t1: UserRole.trainer, t2: UserRole.trainer}
    admin_user, trainer_1 = db.get(User, admin), db.get(User, t1)
    assert admin_user is not None and trainer_1 is not None
    assert access.gyms_managed_by(db, admin_user) == [gym.id]
    # members are spread over the trainers and share with them
    assert {s.member_id for s in access.trainer_members(db, trainer_1)} == {members[0], members[2]}
    membership = repo.get_membership(db, gym.id, members[0])
    assert membership is not None and membership.display_name == "Demo member 1"

    events = _events(db, gym.id)
    assert len(events) == result.audit_events
    assert {e.actor_role for e in events} == {AuditActorRole.system}
    actions = sorted(e.action for e in events)
    assert actions.count("gym.created") == 1
    assert actions.count("membership.created") == 6
    assert actions.count("trainer_assignment.created") == 3
    assert actions.count("user.role_changed") == 3  # admin and two trainers; members stay members


def test_the_seed_is_idempotent(db: Session) -> None:
    ids = {"admin_id": uuid.uuid4(), "trainer_ids": [uuid.uuid4()], "member_ids": [uuid.uuid4()]}
    first = seed_demo_gym(db, member_sharing_consent=True, **ids)  # type: ignore[arg-type]
    before = len(_events(db, first.gym_id))
    again = seed_demo_gym(db, member_sharing_consent=True, **ids)  # type: ignore[arg-type]
    assert (again.gym_id, again.join_code, again.audit_events) == (
        first.gym_id,
        first.join_code,
        0,
    )
    assert len(_events(db, first.gym_id)) == before
    assert db.scalar(select(func.count()).select_from(Gym).where(Gym.name == DEMO_GYM_NAME)) == 1


def test_the_seed_refuses_an_id_in_two_roles_and_never_demotes_a_platform_admin(
    db: Session,
) -> None:
    same = uuid.uuid4()
    with pytest.raises(ValueError, match="one role"):
        seed_demo_gym(db, admin_id=same, member_ids=[same], member_sharing_consent=True)
    platform = user(db, UserRole.platform_admin)
    with pytest.raises(ValueError, match="platform admin"):
        seed_demo_gym(db, admin_id=platform.id, member_sharing_consent=True)


@pytest.mark.parametrize("env", ["production", "staging", "preview"])
def test_the_cli_refuses_hosted_environments(
    env: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(fitpilot_env=env, llm_provider="groq")
    )

    def no_db() -> None:
        raise AssertionError("must not touch the database")

    monkeypatch.setattr("app.core.db.get_db", no_db)
    assert cli.main(["--admin", str(uuid.uuid4())]) == 2
    assert "refusing" in capsys.readouterr().err


def test_allow_hosted_is_an_explicit_override() -> None:
    cli.check_environment("production", allow_hosted=True)
    for env in ("local", "test", "ci"):
        cli.check_environment(env, allow_hosted=False)
    with pytest.raises(cli.RefusedEnvironment):
        cli.check_environment("production", allow_hosted=False)


# --- review fixes: the one-gym rule, roles and consent (FR-11, ADR-0016) -------------------------


@pytest.mark.parametrize("status", list(MembershipStatus))
def test_the_seed_refuses_a_user_with_a_membership_in_another_gym(
    db: Session, status: MembershipStatus
) -> None:
    other = make_gym(db, "Elsewhere")
    someone = user(db, UserRole.member)
    join(db, other.id, someone, status=status)
    for role in ("admin_id", "trainer_ids", "member_ids"):
        ids: dict[str, object] = {"admin_id": uuid.uuid4()}
        ids[role] = someone.id if role == "admin_id" else [someone.id]
        with pytest.raises(ValueError, match="another gym"):
            seed_demo_gym(db, member_sharing_consent=True, **ids)  # type: ignore[arg-type]
        assert someone.role is UserRole.member
        assert repo.get_gym_by_name(db, DEMO_GYM_NAME) is None  # refused before any change


@pytest.mark.parametrize("role", [UserRole.trainer, UserRole.gym_admin])
def test_the_seed_never_changes_a_staff_role_it_did_not_give(db: Session, role: UserRole) -> None:
    staff = user(db, role)  # staff somewhere (or nowhere): not a plain member
    with pytest.raises(ValueError, match="not a member"):
        seed_demo_gym(db, admin_id=uuid.uuid4(), member_ids=[staff.id], member_sharing_consent=True)
    with pytest.raises(ValueError, match="not a member"):
        target = "trainer_ids" if role is UserRole.gym_admin else "admin_id"
        ids: dict[str, object] = {"admin_id": uuid.uuid4()}
        ids[target] = staff.id if target == "admin_id" else [staff.id]
        seed_demo_gym(db, member_sharing_consent=True, **ids)  # type: ignore[arg-type]
    assert staff.role is role


def test_a_rerun_keeps_the_roles_the_seed_gave_but_refuses_to_swap_them(db: Session) -> None:
    admin, trainer = uuid.uuid4(), uuid.uuid4()
    seed_demo_gym(db, admin_id=admin, trainer_ids=[trainer], member_sharing_consent=True)
    again = seed_demo_gym(db, admin_id=admin, trainer_ids=[trainer], member_sharing_consent=True)
    assert again.audit_events == 0
    with pytest.raises(ValueError, match="not a member"):  # the trainer can't become the admin
        seed_demo_gym(db, admin_id=trainer, member_sharing_consent=True)
    with pytest.raises(ValueError, match="not a member"):  # nor a member
        seed_demo_gym(db, admin_id=admin, member_ids=[trainer], member_sharing_consent=True)
    trainer_user = db.get(User, trainer)
    assert trainer_user is not None and trainer_user.role is UserRole.trainer


def test_members_get_no_sharing_consent_unless_the_run_records_it(db: Session) -> None:
    member = uuid.uuid4()
    result = seed_demo_gym(
        db,
        admin_id=uuid.uuid4(),
        trainer_ids=[uuid.uuid4()],
        member_ids=[member],
        member_sharing_consent=False,
    )
    membership = repo.get_membership(db, result.gym_id, member)
    assert membership is not None and membership.sharing_consented_at is None


def test_hosted_runs_refuse_members_and_say_members_join_by_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(fitpilot_env="production", llm_provider="groq")
    )

    def no_db() -> None:
        raise AssertionError("must not touch the database")

    monkeypatch.setattr("app.core.db.get_db", no_db)
    argv = ["--admin", str(uuid.uuid4()), "--member", str(uuid.uuid4()), "--allow-hosted"]
    assert cli.main(argv) == 2
    err = capsys.readouterr().err
    assert "--member" in err and "join code" in err


def test_the_cli_records_consent_only_on_local_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bool] = []

    def fake_seed(db: object, **kwargs: object) -> object:
        seen.append(bool(kwargs["member_sharing_consent"]))
        return SeedResult(uuid.uuid4(), "ABC123", 0)

    class FakeDb:
        def commit(self) -> None: ...
        def rollback(self) -> None: ...

    monkeypatch.setattr(cli, "seed_demo_gym", fake_seed)

    def fake_get_db() -> Iterator[FakeDb]:
        yield FakeDb()

    monkeypatch.setattr("app.core.db.get_db", fake_get_db)
    for env, allow, expected in (
        ("local", False, True),
        ("production", True, False),
        ("ci", True, False),
    ):
        monkeypatch.setattr(
            cli, "get_settings", lambda env=env: Settings(fitpilot_env=env, llm_provider="groq")
        )
        argv = ["--admin", str(uuid.uuid4())] + (["--allow-hosted"] if allow else [])
        assert cli.main(argv) == 0
        assert seen[-1] is expected


LEAKY = (
    "connection to server at aws-0-eu-west-1.pooler.supabase.com, user postgres.secretref failed"
)


@pytest.mark.parametrize("fail_at", ["session", "seed"])
def test_the_cli_prints_only_the_exception_type_on_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fail_at: str
) -> None:
    """The hosted-admin workflow's log is public: never the pooler host or user."""
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr(cli, "get_settings", lambda: Settings(fitpilot_env="local"))

    class FakeDb:
        def commit(self) -> None: ...
        def rollback(self) -> None: ...

    def fake_get_db() -> Iterator[FakeDb]:
        if fail_at == "session":
            raise OperationalError("SELECT 1", {}, Exception(LEAKY))
        yield FakeDb()

    def failing_seed(db: object, **kwargs: object) -> SeedResult:
        raise OperationalError("SELECT 1", {}, Exception(LEAKY))

    monkeypatch.setattr("app.core.db.get_db", fake_get_db)
    monkeypatch.setattr(cli, "seed_demo_gym", failing_seed)
    assert cli.main(["--admin", str(uuid.uuid4())]) == 1
    out = capsys.readouterr()
    assert "OperationalError" in out.err
    assert "pooler" not in out.err + out.out and "secretref" not in out.err + out.out
