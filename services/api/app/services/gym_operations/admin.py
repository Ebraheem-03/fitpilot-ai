"""Running a gym (FR-11, ADR-0016 §2, §6; M5 S2): the rules behind `/admin/...`.

Every gym-scoped function starts with `access.require_gym_admin` (role `gym_admin` + an active
membership of that gym), so a member, a trainer, another gym's admin, a gym admin without an
active membership here and a platform admin all get `ScopeNotFound` (404). A target user who isn't
a member of this gym is `ScopeNotFound` too. Rules the admin may learn about are `GymConflict`
(409). Platform admins create gyms and appoint gym admins (`require_platform_admin`), and get no
member data.

What the admin sees of a member: membership facts and counts of completed workouts recorded in
this gym. Never profile, nutrition, plan or health data.

Each mutating function commits its own change. Every change writes one audit event per fact
in the same transaction (ids and codes only, never names or the join code). Repeating a change
that is already in place writes nothing.

Roles (ADR-0007): `users.role` is global. A gym admin may make a member of their gym a `trainer`
or a trainer a `member` again, never an admin, never themselves or another admin. In M5 a user
belongs to one gym (`membership.py`), so the trainer role applies in that one gym. A trainer who
stops being one (demoted, or appointed gym admin) loses every active assignment, each audited.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import (
    Gym,
    GymMembership,
    MembershipStatus,
    TrainerAssignment,
    User,
    UserRole,
    generate_join_code,
)
from app.repositories import gym_admin as admin_repo
from app.repositories import gym_operations as repo
from app.schemas.gym import GymMembershipView, TrainerAssignmentView
from app.schemas.gym_admin import (
    ANALYTICS_WEEKS,
    ENGAGEMENT_DAYS,
    AdminAuditEvent,
    AdminAuditEventPage,
    AdminMemberPage,
    AdminMemberRow,
    AssignableRole,
    AssignedTrainer,
    GymAnalytics,
    GymSummary,
    GymSummaryList,
    JoinCodeView,
    WeeklySessions,
)
from app.services.gym_operations import access, audit
from app.services.gym_operations.access import ScopeNotFound
from app.services.gym_operations.errors import GymConflict
from app.services.progress.summary import window_start

ADMIN_ROLES = (UserRole.gym_admin, UserRole.platform_admin)


# --- views --------------------------------------------------------------------------------------


def membership_view(membership: GymMembership, role: UserRole) -> GymMembershipView:
    return GymMembershipView(
        id=membership.id,
        gym_id=membership.gym_id,
        user_id=membership.user_id,
        role=role.value,
        display_name=membership.display_name,
        status=membership.status.value,
        sharing_consented_at=membership.sharing_consented_at,
        joined_at=membership.created_at,
    )


def assignment_view(assignment: TrainerAssignment) -> TrainerAssignmentView:
    return TrainerAssignmentView(
        id=assignment.id,
        gym_id=assignment.gym_id,
        trainer_id=assignment.trainer_id,
        member_id=assignment.member_id,
        created_at=assignment.created_at,
        ended_at=assignment.ended_at,
    )


def _summary(gym: Gym) -> GymSummary:
    return GymSummary(id=gym.id, name=gym.name, created_at=gym.created_at)


# --- gyms ---------------------------------------------------------------------------------------


def list_gyms(db: Session, user: User) -> GymSummaryList:
    """A platform admin sees every gym (names only); a gym admin the gyms they manage."""
    if access.can_manage_gyms(user):
        return GymSummaryList(gyms=[_summary(g) for g in admin_repo.list_gyms(db)])
    if user.role is not UserRole.gym_admin:
        raise ScopeNotFound
    managed = access.gyms_managed_by(db, user)
    return GymSummaryList(gyms=[_summary(g) for g in admin_repo.list_gyms(db, managed)])


def create_gym(db: Session, user: User, name: str) -> GymSummary:
    access.require_platform_admin(user)
    gym = repo.add_gym(db, name)
    audit.record(db, user, "gym.created", "gym", gym.id, gym.id)
    db.commit()
    return _summary(gym)


def appoint_gym_admin(
    db: Session, user: User, gym_id: uuid.UUID, target_id: uuid.UUID, *, now: datetime | None = None
) -> GymMembershipView:
    """Make `target_id` a gym admin with an active membership of the gym. Idempotent."""
    access.require_platform_admin(user)
    gym = repo.get_gym(db, gym_id)
    target = admin_repo.get_user(db, target_id)
    if gym is None or target is None:
        raise ScopeNotFound
    if target.role is UserRole.platform_admin:
        raise GymConflict("role_not_changeable", "A platform admin can't be made a gym admin.")
    admin_repo.lock_user(db, target.id)
    memberships = admin_repo.memberships_of(db, target.id)
    if any(m.gym_id != gym_id for m in memberships):
        raise GymConflict("already_in_a_gym", "This user belongs to another gym.")
    membership = memberships[0] if memberships else None
    if (
        membership is not None
        and target.role is UserRole.gym_admin
        and membership.status is MembershipStatus.active
    ):
        return membership_view(membership, target.role)

    if membership is None:
        membership = repo.add_membership(
            db, gym_id=gym_id, user_id=target.id, display_name=None, sharing_consented_at=None
        )
    elif membership.status is not MembershipStatus.active:
        admin_repo.set_status(db, membership, MembershipStatus.active)
    from_role = target.role
    ended = _end_trainer_assignments(db, user, target, "trainer_appointed_admin", now)
    admin_repo.set_role(db, target, UserRole.gym_admin)
    audit.record(
        db,
        user,
        "gym.admin_appointed",
        "user",
        target.id,
        gym_id,
        {
            "membership_id": membership.id,
            "from_role": from_role,
            "to_role": UserRole.gym_admin,
            "assignments_ended": ended,
        },
    )
    db.commit()
    return membership_view(membership, target.role)


# --- members ------------------------------------------------------------------------------------


def member_page(
    db: Session,
    admin: User,
    gym_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
    now: datetime | None = None,
) -> AdminMemberPage:
    access.require_gym_admin(db, admin, gym_id)
    now = now or datetime.now(UTC)
    rows, total = admin_repo.member_page(
        db, gym_id, since=now - timedelta(days=ENGAGEMENT_DAYS), limit=limit, offset=offset
    )
    trainers = admin_repo.active_trainers(db, gym_id, [r.membership.user_id for r in rows])
    members = []
    for row in rows:
        m = row.membership
        t = trainers.get(m.user_id)
        members.append(
            AdminMemberRow(
                membership_id=m.id,
                user_id=m.user_id,
                display_name=m.display_name,
                role=row.role.value,
                status=m.status.value,
                joined_at=m.created_at,
                sharing_consent=m.sharing_consented_at is not None,
                trainer=None
                if t is None
                else AssignedTrainer(
                    trainer_id=t.trainer_id,
                    display_name=t.display_name,
                    assignment_id=t.assignment_id,
                    assigned_at=t.assigned_at,
                ),
                sessions_last_30_days=row.sessions_recent,
                last_workout_at=row.last_workout_at,
            )
        )
    return AdminMemberPage(members=members, total=total, limit=limit, offset=offset)


def _target(db: Session, gym_id: uuid.UUID, user_id: uuid.UUID) -> tuple[GymMembership, User]:
    membership = repo.get_membership(db, gym_id, user_id)
    target = admin_repo.get_user(db, user_id)
    if membership is None or target is None:
        raise ScopeNotFound
    return membership, target


def _changeable(admin: User, target: User) -> None:
    if target.id == admin.id or target.role in ADMIN_ROLES:
        raise GymConflict(
            "role_not_changeable", "Admins can't be changed here, and nor can you yourself."
        )


def set_member_status(
    db: Session, admin: User, gym_id: uuid.UUID, user_id: uuid.UUID, status: MembershipStatus
) -> GymMembershipView:
    """Pause, cancel or reactivate a membership. A paused or cancelled member is hidden from their
    trainer at once (`access.py` needs an active membership); the assignment stays, so it works
    again on reactivation."""
    access.require_gym_admin(db, admin, gym_id)
    membership, target = _target(db, gym_id, user_id)
    _changeable(admin, target)
    if membership.status is not status:
        from_status = membership.status
        admin_repo.set_status(db, membership, status)
        audit.record(
            db,
            admin,
            "membership.status_changed",
            "membership",
            membership.id,
            gym_id,
            {"member_id": user_id, "from_status": from_status, "to_status": status},
        )
        db.commit()
    return membership_view(membership, target.role)


# --- trainer assignments ------------------------------------------------------------------------


def assign_trainer(
    db: Session,
    admin: User,
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    trainer_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> TrainerAssignmentView:
    access.require_gym_admin(db, admin, gym_id)
    membership, member = _target(db, gym_id, member_id)
    if member.role is not UserRole.member:
        raise GymConflict("not_a_member", "Only a member (not a trainer or admin) gets a trainer.")
    if membership.sharing_consented_at is None:
        raise GymConflict(
            "sharing_consent_missing",
            "This member hasn't agreed that the gym's trainers may see their training.",
        )
    trainer = admin_repo.get_user(db, trainer_id)
    trainer_ms = repo.get_membership(db, gym_id, trainer_id)
    if (
        trainer is None
        or trainer.role is not UserRole.trainer
        or trainer_ms is None
        or trainer_ms.status is not MembershipStatus.active
    ):
        raise GymConflict("not_a_trainer_here", "That person isn't an active trainer of this gym.")

    admin_repo.lock_user(db, member_id)  # one active assignment per member (partial unique index)
    current = repo.active_assignment(db, gym_id, member_id)
    if current is not None and current.trainer_id == trainer_id:
        return assignment_view(current)
    if current is not None:
        _end(db, admin, current, "reassigned", now)
    assignment = repo.add_assignment(db, gym_id=gym_id, trainer_id=trainer_id, member_id=member_id)
    audit.record(
        db,
        admin,
        "assignment.created",
        "trainer_assignment",
        assignment.id,
        gym_id,
        {"member_id": member_id, "trainer_id": trainer_id},
    )
    db.commit()
    return assignment_view(assignment)


def unassign_trainer(
    db: Session,
    admin: User,
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> None:
    access.require_gym_admin(db, admin, gym_id)
    _target(db, gym_id, member_id)
    admin_repo.lock_user(db, member_id)
    current = repo.active_assignment(db, gym_id, member_id)
    if current is None:
        raise ScopeNotFound
    _end(db, admin, current, "unassigned", now)
    db.commit()


def _end(
    db: Session, actor: User, assignment: TrainerAssignment, cause: str, now: datetime | None
) -> None:
    repo.end_assignment(db, assignment, now or datetime.now(UTC))
    audit.record(
        db,
        actor,
        "assignment.ended",
        "trainer_assignment",
        assignment.id,
        assignment.gym_id,
        {
            "member_id": assignment.member_id,
            "trainer_id": assignment.trainer_id,
            "cause_code": cause,
        },
    )


def _end_trainer_assignments(
    db: Session, actor: User, trainer: User, cause: str, now: datetime | None
) -> int:
    assignments = admin_repo.active_assignments_of_trainer(db, trainer.id)
    for assignment in assignments:
        _end(db, actor, assignment, cause, now)
    return len(assignments)


# --- roles --------------------------------------------------------------------------------------


def change_role(
    db: Session,
    admin: User,
    gym_id: uuid.UUID,
    user_id: uuid.UUID,
    role: AssignableRole,
    *,
    now: datetime | None = None,
) -> GymMembershipView:
    access.require_gym_admin(db, admin, gym_id)
    membership, target = _target(db, gym_id, user_id)
    _changeable(admin, target)
    to_role = UserRole(role)
    if target.role is to_role:
        return membership_view(membership, target.role)
    if to_role is UserRole.trainer and membership.status is not MembershipStatus.active:
        raise GymConflict(
            "membership_not_active", "Only an active member of the gym can become a trainer."
        )
    admin_repo.lock_user(db, target.id)
    from_role = target.role
    metadata: dict[str, object] = {"from_role": from_role, "to_role": to_role}
    if from_role is UserRole.trainer:
        metadata["assignments_ended"] = _end_trainer_assignments(
            db, admin, target, "trainer_demoted", now
        )
    admin_repo.set_role(db, target, to_role)
    audit.record(db, admin, "user.role_changed", "user", target.id, gym_id, metadata)
    db.commit()
    return membership_view(membership, target.role)


# --- join code ----------------------------------------------------------------------------------


def join_code(db: Session, admin: User, gym_id: uuid.UUID) -> JoinCodeView:
    access.require_gym_admin(db, admin, gym_id)
    gym = repo.get_gym(db, gym_id)
    if gym is None:  # pragma: no cover - the admin's membership implies the gym
        raise ScopeNotFound
    return JoinCodeView(gym_id=gym.id, join_code=gym.join_code)


def rotate_join_code(db: Session, admin: User, gym_id: uuid.UUID) -> JoinCodeView:
    """A fresh code; the old one stops working at once. Members who joined stay members."""
    access.require_gym_admin(db, admin, gym_id)
    gym = repo.get_gym(db, gym_id)
    if gym is None:  # pragma: no cover
        raise ScopeNotFound
    code = generate_join_code()
    # 31^10 codes: a collision is practically impossible, but never hand out another gym's code
    while code == gym.join_code or repo.get_gym_by_join_code(db, code) is not None:
        code = generate_join_code()  # pragma: no cover
    admin_repo.set_join_code(db, gym, code)
    audit.record(db, admin, "gym.join_code_rotated", "gym", gym.id, gym.id)
    db.commit()
    return JoinCodeView(gym_id=gym.id, join_code=gym.join_code)


# --- audit trail --------------------------------------------------------------------------------


def audit_page(
    db: Session, admin: User, gym_id: uuid.UUID, *, limit: int, before: datetime | None
) -> AdminAuditEventPage:
    """The gym's events, newest first. The actor's display name is looked up now, and only while
    they are a member of this gym; otherwise the stored role is all the admin gets."""
    access.require_gym_admin(db, admin, gym_id)
    rows = list(repo.list_audit_events(db, gym_id, limit=limit + 1, before=before))
    more = len(rows) > limit
    rows = rows[:limit]
    actors = sorted({r.actor_id for r in rows if r.actor_id is not None})
    names = admin_repo.display_names(db, gym_id, actors)
    events = [
        AdminAuditEvent(
            id=r.id,
            created_at=r.created_at,
            actor_id=r.actor_id,
            actor_role=r.actor_role.value,
            action=r.action,
            target_type=r.target_type,
            target_id=r.target_id,
            gym_id=r.gym_id,
            metadata=r.details,
            actor_display_name=None if r.actor_id is None else names.get(r.actor_id),
        )
        for r in rows
    ]
    next_before = rows[-1].created_at if more and rows else None
    return AdminAuditEventPage(events=events, next_before=next_before)


# --- analytics ----------------------------------------------------------------------------------


def analytics(
    db: Session, admin: User, gym_id: uuid.UUID, *, now: datetime | None = None
) -> GymAnalytics:
    """Aggregates for the gym (blueprint §7): counts only, no per-member rows. Weeks run Monday to
    Sunday in UTC like the progress view."""
    access.require_gym_admin(db, admin, gym_id)
    now = now or datetime.now(UTC)
    statuses = admin_repo.status_counts(db, gym_id)
    since = window_start(now, ANALYTICS_WEEKS)
    per_week = admin_repo.completed_per_week(db, gym_id, since)
    weeks = [since.date() + timedelta(weeks=i) for i in range(ANALYTICS_WEEKS)]
    return GymAnalytics(
        gym_id=gym_id,
        generated_at=now,
        members_active=statuses.get(MembershipStatus.active, 0),
        members_paused=statuses.get(MembershipStatus.paused, 0),
        members_cancelled=statuses.get(MembershipStatus.cancelled, 0),
        trainers=admin_repo.active_with_role(db, gym_id, UserRole.trainer),
        members_without_trainer=admin_repo.active_members_without_trainer(db, gym_id),
        sessions_per_week=[
            WeeklySessions(week_start=w, sessions_completed=per_week.get(w, 0)) for w in weeks
        ],
        open_escalations=admin_repo.unresolved_escalations(db, gym_id),
    )
