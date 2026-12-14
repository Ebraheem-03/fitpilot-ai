"""Apply Alembic migrations to the HOSTED database (M5 S8, NFR-Portability; ADR-0005).

    cd services/api
    HOSTED_DATABASE_URL=... uv run python -m app.scripts.migrate_hosted

The deploy workflow runs this before it asks Render to deploy, so the new code always meets a
database at its head (`/health/ready`). It is the mirror image of the test suite's guard
(tests/conftest.py refuses any host that ISN'T local): this refuses any host that IS local, so a
mistyped secret can't migrate a developer database by accident. A `postgresql://` URL (as the
Supabase dashboard gives it) gets the psycopg driver the API uses.

Prints the revision before and after, never the URL, its host or the exception text.
Exit codes: 0 migrated (or already at head), 1 migration failed, 2 refused.
"""

import os
import sys

from alembic import command
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, make_url, pool
from sqlalchemy.engine import URL
from sqlalchemy.exc import ArgumentError

from app.core.paths import API_ROOT

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0", "db"})  # noqa: S104
DRIVER = "postgresql+psycopg"


class RefusedDatabase(Exception):
    """The URL is not a hosted Postgres database. The message never contains the URL."""


def hosted_url(raw: str) -> str:
    try:
        url: URL = make_url(raw.strip())
    except ArgumentError:
        raise RefusedDatabase("HOSTED_DATABASE_URL is not a database URL") from None
    if url.get_backend_name() != "postgresql":
        raise RefusedDatabase("HOSTED_DATABASE_URL must be a PostgreSQL URL")
    host = (url.host or "").lower()
    if not host or host in LOCAL_HOSTS or host.startswith("127."):
        raise RefusedDatabase("HOSTED_DATABASE_URL points at a local database; refusing")
    return url.set(drivername=DRIVER).render_as_string(hide_password=False)


def _revisions(url: str) -> str:
    engine = create_engine(url, poolclass=pool.NullPool, connect_args={"connect_timeout": 15})
    try:
        with engine.connect() as conn:
            heads = MigrationContext.configure(conn).get_current_heads()
    finally:
        engine.dispose()
    return ",".join(sorted(heads)) or "none"


def upgrade(url: str) -> tuple[str, str]:
    """Migrate to head; return the revision(s) before and after."""
    from alembic.config import Config

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    cfg.attributes["database_url"] = url
    before = _revisions(url)
    command.upgrade(cfg, "head")
    return before, _revisions(url)


def main() -> int:
    raw = os.environ.get("HOSTED_DATABASE_URL", "")
    if not raw.strip():
        print("HOSTED_DATABASE_URL is not set", file=sys.stderr)
        return 2
    try:
        url = hosted_url(raw)
    except RefusedDatabase as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        before, after = upgrade(url)
    except Exception as e:  # the text may contain the DSN: print the type only
        print(f"migration failed ({type(e).__name__})", file=sys.stderr)
        return 1
    print(f"revision before: {before}")
    print(f"revision after:  {after}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
