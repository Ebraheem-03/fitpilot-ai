"""Which Alembic revision(s) the connected database is at (M5 S0, `/health/ready`)."""

from alembic.migration import MigrationContext
from sqlalchemy.orm import Session


def current_revisions(db: Session) -> frozenset[str]:
    """Empty when the database was never migrated (no `alembic_version` table)."""
    context = MigrationContext.configure(db.connection())
    return frozenset(context.get_current_heads())
