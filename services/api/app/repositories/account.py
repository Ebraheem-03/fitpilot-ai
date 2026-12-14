"""Reads for the account export (FR-01, M5 S7). Every query is scoped to one `user_id`; nothing
here joins another member's rows (escalations are the ones ABOUT the member)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    CoachConversationRecord,
    CoachMessageRecord,
    Escalation,
    Gym,
    GymMembership,
    MealPlanRecord,
    PerformanceRecord,
    SessionEventRow,
    TrainingPlanRecord,
    WorkoutSession,
)


def training_plans(db: Session, user_id: uuid.UUID) -> Sequence[TrainingPlanRecord]:
    return db.scalars(
        select(TrainingPlanRecord)
        .where(TrainingPlanRecord.user_id == user_id)
        .order_by(TrainingPlanRecord.version.desc())
    ).all()


def workout_sessions(db: Session, user_id: uuid.UUID) -> Sequence[WorkoutSession]:
    return db.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == user_id)
        .order_by(WorkoutSession.started_at.desc(), WorkoutSession.id)
    ).all()


def event_counts(db: Session, user_id: uuid.UUID) -> dict[uuid.UUID, dict[str, int]]:
    """session id -> {event type: stored events}, for the member's own sessions."""
    rows = db.execute(
        select(SessionEventRow.session_id, SessionEventRow.type, func.count())
        .join(WorkoutSession, WorkoutSession.id == SessionEventRow.session_id)
        .where(WorkoutSession.user_id == user_id)
        .group_by(SessionEventRow.session_id, SessionEventRow.type)
    ).all()
    out: dict[uuid.UUID, dict[str, int]] = {}
    for session_id, type_, n in rows:
        out.setdefault(session_id, {})[type_.value] = int(n)
    return out


def performance_records(db: Session, user_id: uuid.UUID) -> Sequence[PerformanceRecord]:
    return db.scalars(
        select(PerformanceRecord)
        .where(PerformanceRecord.user_id == user_id)
        .order_by(PerformanceRecord.created_at.desc(), PerformanceRecord.id)
    ).all()


def meal_plans(db: Session, user_id: uuid.UUID) -> Sequence[MealPlanRecord]:
    return db.scalars(
        select(MealPlanRecord)
        .where(MealPlanRecord.user_id == user_id)
        .order_by(MealPlanRecord.version.desc())
    ).all()


def coach_conversations(
    db: Session, user_id: uuid.UUID
) -> list[tuple[CoachConversationRecord, list[CoachMessageRecord]]]:
    """Every stored conversation with every stored message (oldest first; a reply after the
    message it answers), newest conversation first."""
    conversations = db.scalars(
        select(CoachConversationRecord)
        .where(CoachConversationRecord.user_id == user_id)
        .order_by(CoachConversationRecord.created_at.desc(), CoachConversationRecord.id)
    ).all()
    messages = db.scalars(
        select(CoachMessageRecord)
        .where(CoachMessageRecord.user_id == user_id)
        .order_by(CoachMessageRecord.created_at, CoachMessageRecord.role.desc())
    ).all()
    by_conversation: dict[uuid.UUID, list[CoachMessageRecord]] = {}
    for m in messages:
        by_conversation.setdefault(m.conversation_id, []).append(m)
    return [(c, by_conversation.get(c.id, [])) for c in conversations]


def memberships(db: Session, user_id: uuid.UUID) -> Sequence[tuple[GymMembership, str]]:
    rows = db.execute(
        select(GymMembership, Gym.name)
        .join(Gym, Gym.id == GymMembership.gym_id)
        .where(GymMembership.user_id == user_id)
        .order_by(GymMembership.created_at, GymMembership.id)
    ).all()
    return [(m, name) for m, name in rows]


def escalations(db: Session, user_id: uuid.UUID) -> Sequence[Escalation]:
    return db.scalars(
        select(Escalation)
        .where(Escalation.member_id == user_id)
        .order_by(Escalation.created_at.desc(), Escalation.id)
    ).all()
