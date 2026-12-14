"""The member's own account: export everything we hold, or delete it (FR-01, ADR-0007, M5 S7).

- `export(db, user)`: one `AccountExport` document, built only from rows keyed to the caller.
- `delete_account(db, user)`: in ONE transaction, write the `account.deleted` audit event (actor
  = the user, no metadata), record the tombstone (so provisioning never brings the `sub` back) and
  delete the `users` row; every table keyed to it cascades. Audit rows stay, with ids only
  (ADR-0016 §6). The Supabase Auth user is not touched here: there is no service-role key in
  the API's settings (on purpose), so the runbook says to remove it in the Supabase dashboard;
  until then its tokens get 403 `account_deleted`.

Logs carry counts and ids only.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import SessionEventType, User
from app.repositories import account as repo
from app.repositories import coach as coach_repo
from app.repositories import nutrition as nutrition_repo
from app.repositories import profiles as profiles_repo
from app.repositories import users as users_repo
from app.schemas.account import (
    ACCOUNT_EXPORT_FORMAT_VERSION,
    AccountExport,
    ConsentRecord,
    ExportedAccount,
    ExportedCoachConversation,
    ExportedConsents,
    ExportedGymMembership,
    ExportedPerformanceRecord,
    ExportedProfile,
    ExportedWorkoutSession,
    SessionEventCounts,
)
from app.schemas.gym import EscalationView
from app.schemas.nutrition import NutritionPreferencesOut
from app.services.coaching.service import to_message
from app.services.gym_operations import audit
from app.services.nutrition import service as nutrition
from app.services.plans import service as plans

logger = logging.getLogger("fitpilot.account")


def _consent(at: datetime | None, version: int | None) -> ConsentRecord | None:
    if at is None or version is None:
        return None
    return ConsentRecord(consented_at=at, version=version)


def _counts(by_type: dict[str, int]) -> SessionEventCounts:
    per_type = {t.value: by_type.get(t.value, 0) for t in SessionEventType}
    return SessionEventCounts(total=sum(per_type.values()), **per_type)


def export(db: Session, user: User) -> AccountExport:
    profile = profiles_repo.get(db, user.id)
    preferences = nutrition_repo.get_preferences(db, user.id)
    counts = repo.event_counts(db, user.id)
    conversations = repo.coach_conversations(db, user.id)
    proposal_ids = [
        m.proposal_plan_id
        for _, messages in conversations
        for m in messages
        if m.proposal_plan_id is not None
    ]
    states = coach_repo.proposal_states(db, user.id, proposal_ids)

    document = AccountExport(
        format_version=ACCOUNT_EXPORT_FORMAT_VERSION,
        exported_at=datetime.now(UTC),
        account=ExportedAccount(
            id=user.id, role=user.role.value, status=user.status.value, created_at=user.created_at
        ),
        profile=(
            None
            if profile is None
            else ExportedProfile(
                primary_goal=profile.primary_goal.value,
                experience_level=profile.experience_level.value,
                days_per_week=profile.days_per_week,
                session_minutes=profile.session_minutes,
                equipment=profile.equipment,
                created_at=profile.created_at,
                updated_at=profile.updated_at,
            )
        ),
        consents=ExportedConsents(
            tracking_data=(
                None
                if profile is None
                else _consent(
                    profile.tracking_data_consent_at, profile.tracking_data_consent_version
                )
            ),
            chat_storage=(
                None
                if profile is None
                else _consent(profile.chat_storage_consent_at, profile.chat_storage_consent_version)
            ),
            chat_history_cleared_at=None if profile is None else profile.chat_history_cleared_at,
        ),
        training_plans=[plans.to_out(p) for p in repo.training_plans(db, user.id)],
        workout_sessions=[
            ExportedWorkoutSession(
                id=s.id,
                status=s.status.value,
                training_plan_id=s.training_plan_id,
                plan_day_index=s.plan_day_index,
                gym_id=s.gym_id,
                started_at=s.started_at,
                completed_at=s.completed_at,
                perceived_difficulty=s.perceived_difficulty,
                note=s.note,
                summary=s.summary,
                event_counts=_counts(counts.get(s.id, {})),
            )
            for s in repo.workout_sessions(db, user.id)
        ],
        performance_records=[
            ExportedPerformanceRecord(
                id=r.id,
                session_id=r.session_id,
                gym_id=r.gym_id,
                exercise_id=r.exercise_id,
                skipped=r.skipped,
                tracked=r.tracked,
                set_count=r.set_count,
                total_reps=r.total_reps,
                total_duration_s=r.total_duration_s,
                avg_tracking_confidence=(
                    None if r.avg_tracking_confidence is None else float(r.avg_tracking_confidence)
                ),
                tracking_degraded_ms=r.tracking_degraded_ms,
                cue_count=r.cue_count,
                cue_counts=r.cue_counts,
                created_at=r.created_at,
            )
            for r in repo.performance_records(db, user.id)
        ],
        nutrition_preferences=(
            None if preferences is None else NutritionPreferencesOut.model_validate(preferences)
        ),
        meal_plans=[nutrition.to_out(p) for p in repo.meal_plans(db, user.id)],
        coach_conversations=[
            ExportedCoachConversation(
                id=c.id,
                created_at=c.created_at,
                consent_version=c.consent_version,
                messages=[to_message(m, states) for m in messages],
            )
            for c, messages in conversations
        ],
        gym_memberships=[
            ExportedGymMembership(
                gym_id=m.gym_id,
                gym_name=name,
                display_name=m.display_name,
                status=m.status.value,
                joined_at=m.created_at,
                sharing_consented_at=m.sharing_consented_at,
            )
            for m, name in repo.memberships(db, user.id)
        ],
        escalations=[
            EscalationView.model_validate(e, from_attributes=True)
            for e in repo.escalations(db, user.id)
        ],
    )
    log_event(
        logger,
        "account.exported",
        plans=len(document.training_plans),
        sessions=len(document.workout_sessions),
        conversations=len(document.coach_conversations),
    )
    return document


def delete_account(db: Session, user: User) -> None:
    """Everything in one transaction: audit event, tombstone, then the cascade from `users`."""
    user_id = user.id
    audit.record(db, user, "account.deleted", "user", user_id, None)
    users_repo.add_tombstone(db, user_id)
    users_repo.delete_user(db, user_id)
    db.commit()
    db.expunge_all()  # the cascaded rows are gone; nothing stale stays in this session
    log_event(logger, "account.deleted")
