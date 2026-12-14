"""Readiness (M5 S0, NFR-Portability, FR-13): the process can serve real requests.

`/health` is liveness (the process answers). `/health/ready` is 200 only when the database answers
and its Alembic revision equals the code's head, so a deploy whose migrations didn't run, or a
database the API can't reach, never reports ready. Failures give a fixed reason code, never the
exception text or the DSN.
"""

from functools import lru_cache
from typing import Literal

from alembic.script import ScriptDirectory
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.paths import API_ROOT
from app.repositories.migrations import current_revisions
from app.services.catalog import load_catalog
from app.services.nutrition.data import load_nutrition_data

NotReadyReason = Literal["database_unreachable", "migrations_not_at_head"]


@lru_cache
def code_heads() -> frozenset[str]:
    return frozenset(ScriptDirectory(str(API_ROOT / "alembic")).get_heads())


def not_ready_reason(db: Session) -> NotReadyReason | None:
    """None when ready; otherwise why not."""
    try:
        revisions = current_revisions(db)
    except SQLAlchemyError:
        return "database_unreachable"
    return None if revisions == code_heads() else "migrations_not_at_head"


def load_runtime_data() -> None:
    """Validate the catalogue and nutrition data once at startup: missing or invalid files (e.g. an
    image built without `data/`) stop the process at boot instead of failing a later request."""
    load_catalog()
    load_nutrition_data()
