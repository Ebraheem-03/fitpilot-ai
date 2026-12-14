"""account_tombstones: deleted accounts are never provisioned again (M5 S7, FR-01)

ADR-0007 consequences: deleting an account deletes our rows, and just-in-time provisioning must
never resurrect the user. One row per deleted account, keyed by `sha256(sub)` in hex (64
characters, CHECKed), with the time of deletion and nothing else.

Why the hash and not the `sub`: the table then isn't a readable roster of former members' ids in a
backup or a dump, while a request still finds its tombstone by hashing the token's `sub`. This is
data minimisation, not anonymity: `sub` is a random UUID that anyone holding it can hash, and
`audit_events` keeps plain actor ids on purpose (ADR-0016 §6). A keyed hash (HMAC) would need a new
long-lived secret whose loss un-tombstones everyone; not worth it for a pseudonymous UUID.

Same posture as 0001-0011: RLS enabled with no policies and the Data API roles' grants revoked.
Downgrade drops the table: deleted members could then be provisioned again as new, empty accounts.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REVOKE = """
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON TABLE public.account_tombstones FROM %I', r);
    END IF;
  END LOOP;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "account_tombstones",
        sa.Column("sub_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sub_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_account_tombstones_sub_hash_hex")
        ),
        sa.PrimaryKeyConstraint("sub_hash", name=op.f("pk_account_tombstones")),
    )
    op.execute("ALTER TABLE account_tombstones ENABLE ROW LEVEL SECURITY")
    op.execute(_REVOKE)


def downgrade() -> None:
    # Dropping the table drops its RLS state and grants with it.
    op.drop_table("account_tombstones")
