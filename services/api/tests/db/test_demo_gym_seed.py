"""M5 S1: the demo gym seed (FR-11). Idempotent, audited, local/CI only."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AuditActorRole, AuditEvent, Gym, User, UserRole
from app.repositories import gym_operations as repo
from app.scripts import seed_demo_gym as cli
from app.services.gym_operations import access
from app.services.gym_operations.demo_seed import DEMO_GYM_NAME, seed_demo_gym
from tests.db.gym_helpers import user


def _events(db: Session, gym_id: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.gym_id == gym_id)))


def test_the_seed_builds_a_working_demo_gym_and_audits_it(db: Session) -> None:
    admin, t1, t2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    members = [uuid.uuid4() for _ in range(3)]
    result = seed_demo_gym(db, admin_id=admin, trainer_ids=[t1, t2], member_ids=members)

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
    first = seed_demo_gym(db, **ids)  # type: ignore[arg-type]
    before = len(_events(db, first.gym_id))
    again = seed_demo_gym(db, **ids)  # type: ignore[arg-type]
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
        seed_demo_gym(db, admin_id=same, member_ids=[same])
    platform = user(db, UserRole.platform_admin)
    with pytest.raises(ValueError, match="platform admin"):
        seed_demo_gym(db, admin_id=platform.id)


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
