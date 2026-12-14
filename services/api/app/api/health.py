import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.logging import log_event
from app.services import readiness

router = APIRouter()
logger = logging.getLogger("fitpilot.health")


@router.get("/health/ready", tags=["ops"])
def ready(db: Annotated[Session, Depends(get_db)]) -> JSONResponse:
    """Readiness: 200 when the DB answers and is migrated to the code's head, else 503 + reason."""
    reason = readiness.not_ready_reason(db)
    if reason is not None:
        log_event(logger, "health.not_ready", reason=reason)
        return JSONResponse({"status": "not_ready", "reason": reason}, status_code=503)
    return JSONResponse({"status": "ready", "migrations": "head"})
