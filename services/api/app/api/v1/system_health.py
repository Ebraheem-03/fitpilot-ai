"""`GET /admin/system-health` (FR-13, M5 S6): operational aggregates for platform admins.

Role gate answers **404**, not 403, with the same body as an unknown route: ADR-0016 §2 has every
caller without access get 404 (a member, a trainer or a gym admin can't tell the endpoint exists),
and the web page answers the same way (`notFound()`). `require_role` answers 403 and is left
unchanged for any endpoint that wants it. The response holds no member data (ADR-0016 §2:
platform admins "read system health; they get no member data").
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.metrics import metrics
from app.models import User, UserRole
from app.schemas.system_health import SystemHealth
from app.services import system_health

router = APIRouter()
logger = logging.getLogger("fitpilot.admin")


def platform_admin(user: CurrentUser) -> User:
    if user.role is not UserRole.platform_admin:
        log_event(logger, "admin.denied", logging.WARNING, resource="system_health")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    return user


@router.get("/system-health", response_model=SystemHealth)
def get_system_health(
    _: Annotated[User, Depends(platform_admin)],
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SystemHealth:
    result = system_health.build(db, metrics, settings.fitpilot_env)
    log_event(logger, "admin.system_health_read")
    return result
