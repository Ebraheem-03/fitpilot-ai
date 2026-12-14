"""SQLAlchemy models. Importing this package registers every table on `Base.metadata` (Alembic)."""

from app.models.account import AccountTombstone
from app.models.base import Base
from app.models.coach import (
    CoachConversationRecord,
    CoachMessageRecord,
    CoachOutcome,
    CoachRole,
)
from app.models.gym import Gym, GymMembership, MembershipStatus, generate_join_code
from app.models.gym_operations import (
    AuditActorRole,
    AuditEvent,
    Escalation,
    EscalationSource,
    EscalationStatus,
    TrainerAssignment,
)
from app.models.nutrition import (
    BudgetLevel,
    DietaryPattern,
    MealPlanGenerationClaim,
    MealPlanRecord,
    MemberNutritionProfile,
)
from app.models.plan import (
    PlanGenerationClaim,
    PlannedExerciseRecord,
    PlanSource,
    PlanStatus,
    TrainingPlanRecord,
    Weekday,
)
from app.models.profile import ExperienceLevel, Goal, MemberProfile
from app.models.session import (
    PerformanceRecord,
    SessionEventRow,
    SessionEventType,
    SessionStatus,
    WorkoutSession,
)
from app.models.user import User, UserRole, UserStatus

__all__ = [
    "AccountTombstone",
    "AuditActorRole",
    "AuditEvent",
    "Base",
    "BudgetLevel",
    "CoachConversationRecord",
    "CoachMessageRecord",
    "CoachOutcome",
    "CoachRole",
    "DietaryPattern",
    "Escalation",
    "EscalationSource",
    "EscalationStatus",
    "ExperienceLevel",
    "Goal",
    "Gym",
    "GymMembership",
    "MealPlanGenerationClaim",
    "MealPlanRecord",
    "MemberNutritionProfile",
    "MemberProfile",
    "MembershipStatus",
    "PerformanceRecord",
    "PlanGenerationClaim",
    "PlanSource",
    "PlanStatus",
    "PlannedExerciseRecord",
    "SessionEventRow",
    "SessionEventType",
    "SessionStatus",
    "TrainerAssignment",
    "TrainingPlanRecord",
    "User",
    "UserRole",
    "UserStatus",
    "Weekday",
    "WorkoutSession",
    "generate_join_code",
]
