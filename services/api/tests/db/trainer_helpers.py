"""A small gym world for the trainer and escalation API tests (M5 S3-S4, ADR-0016).

Gym A: trainer `coach` assigned to `member` (who has an active plan), an unassigned trainer
`bystander`, the gym's admin and a second member `other_member`. Gym B: its own trainer and admin.
Members are provisioned through the API (profile and plan), staff straight into the DB with their
role, and memberships / assignments through S1's builders (the admin API is another slice).
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import JsonFormatter
from app.models import AuditEvent, Gym, User, UserRole
from app.services.llm import FakeReply
from tests.auth_helpers import bearer
from tests.db.gym_helpers import assign, gym, join, user
from tests.db.plan_helpers import generate, llm, member
from tests.llm_helpers import VALID_PLAN

TRAINER = "/api/v1/trainer"
MEMBERS = f"{TRAINER}/members"
TRAINER_ESCALATIONS = f"{TRAINER}/escalations"
ESCALATIONS = "/api/v1/escalations"
PLANS = "/api/v1/training-plans"

Headers = dict[str, str]


@dataclass
class Person:
    user: User
    headers: Headers

    @property
    def id(self) -> uuid.UUID:
        return self.user.id


@dataclass
class World:
    gym_a: Gym
    gym_b: Gym
    coach: Person  # trainer in A, assigned to `member`
    bystander: Person  # trainer in A, assigned to nobody
    foreign_trainer: Person  # trainer in B, with a member of their own
    admin_a: Person
    admin_b: Person
    member: Person  # in A, consenting, active plan
    other_member: Person  # in A, consenting, no trainer


def staff(db: Session, role: UserRole, gym_id: uuid.UUID, name: str) -> Person:
    who = user(db, role)
    join(db, gym_id, who, display_name=name)
    return Person(who, bearer(who.id))


def planned(api: TestClient, db: Session) -> Person:
    sub, headers = member(api)
    with llm(FakeReply.ok(VALID_PLAN)):
        assert generate(api, headers).status_code == 201
    found = db.get(User, sub)
    assert found is not None
    return Person(found, headers)


def build_world(api: TestClient, db: Session) -> World:
    gym_a, gym_b = gym(db, "Gym A"), gym(db, "Gym B")
    coach = staff(db, UserRole.trainer, gym_a.id, "Coach")
    bystander = staff(db, UserRole.trainer, gym_a.id, "Other coach")
    foreign = staff(db, UserRole.trainer, gym_b.id, "Far coach")
    admin_a = staff(db, UserRole.gym_admin, gym_a.id, "Desk A")
    admin_b = staff(db, UserRole.gym_admin, gym_b.id, "Desk B")
    the_member = planned(api, db)
    join(db, gym_a.id, the_member.user, display_name="Sam")
    assign(db, gym_a.id, coach.user, the_member.user)
    other = planned(api, db)
    join(db, gym_a.id, other.user, display_name="Alex")
    far_member = planned(api, db)
    join(db, gym_b.id, far_member.user, display_name="Kim")
    assign(db, gym_b.id, foreign.user, far_member.user)
    return World(gym_a, gym_b, coach, bystander, foreign, admin_a, admin_b, the_member, other)


@pytest.fixture
def world(api: TestClient, db: Session) -> World:
    return build_world(api, db)


def outsiders(w: World) -> list[Person]:
    """Everyone who must get 404 for the coach's member: an unassigned trainer in the same gym,
    another gym's trainer, both admins, the member themself and another member."""
    return [w.bystander, w.foreign_trainer, w.admin_a, w.admin_b, w.member, w.other_member]


def audit_rows(db: Session, action: str) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def log_text(caplog: pytest.LogCaptureFixture) -> str:
    fmt = JsonFormatter()
    return "\n".join(fmt.format(r) for r in caplog.records if r.name.startswith("fitpilot"))


def log_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    fmt = JsonFormatter()
    return [json.loads(fmt.format(r)) for r in caplog.records if r.name.startswith("fitpilot")]
