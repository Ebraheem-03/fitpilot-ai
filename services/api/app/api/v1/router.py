from fastapi import APIRouter

from app.api.v1 import (
    coach,
    escalations,
    exercises,
    nutrition,
    profiles,
    progress,
    trainer,
    training_plans,
    users,
    workout_sessions,
)

api_router = APIRouter()
api_router.include_router(exercises.router, prefix="/exercises", tags=["exercises"])
api_router.include_router(profiles.router, prefix="/profiles", tags=["profiles"])
api_router.include_router(
    nutrition.preferences_router, prefix="/profiles/me/nutrition", tags=["nutrition"]
)
api_router.include_router(nutrition.plans_router, prefix="/nutrition-plans", tags=["nutrition"])
api_router.include_router(nutrition.data_router, prefix="/nutrition", tags=["nutrition"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(training_plans.router, prefix="/training-plans", tags=["training-plans"])
api_router.include_router(
    workout_sessions.router, prefix="/workout-sessions", tags=["workout-sessions"]
)
api_router.include_router(coach.router, prefix="/coach", tags=["coach"])
api_router.include_router(progress.router, prefix="/progress", tags=["progress"])
api_router.include_router(trainer.router, prefix="/trainer", tags=["trainer"])
api_router.include_router(escalations.router, prefix="/escalations", tags=["escalations"])

# Blueprint §7 — add routers here as milestones land:
#   trainer / admin (FR-11, M5)
