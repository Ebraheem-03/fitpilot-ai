"""plan modification: proposals and who/why/what for every plan version (M4 S5, FR-02, FR-10)

A change to the member's plan is a new `training_plans` row, never an edit of an old one. This adds
what such a row needs to say about itself:

- `source` (generated | member_modification | adjustment_rule | assistant): who made it.
  Existing rows are all `generated`.
- `reason`: the member's note, or the rule's / assistant's stated reason.
- `parent_plan_id`: the version it was made from. ON DELETE SET NULL (one nullable column, so no
  check constraint can break); plans are only deleted with their member, in one statement.
- `changes` (JSONB): what differs from the parent, computed by the server.
- `decided_at`: when the member confirmed or declined a proposal.
- `status` gains `proposed` (stored, not active until the member confirms), `declined` and
  `expired` (the plan it was based on was replaced first). A partial unique index allows one
  `proposed` version per member, like the one-`active` index from 0004.

No new table: RLS, the revoked Data API grants and the `user_id` scoping index (the unique
`(user_id, version)`) of `training_plans` already apply.

Downgrade deletes the proposed / declined / expired rows (they have no meaning before this
migration) and drops the new columns, which loses who/why/what for changes that were applied.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_STATUSES = ("active", "needs_review", "superseded")
_NEW_STATUSES = (*_OLD_STATUSES, "proposed", "declined", "expired")
_SOURCES = ("generated", "member_modification", "adjustment_rule", "assistant")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column(
        "training_plans",
        sa.Column("source", sa.String(length=32), server_default="generated", nullable=False),
    )
    op.add_column("training_plans", sa.Column("reason", sa.String(length=200), nullable=True))
    op.add_column("training_plans", sa.Column("parent_plan_id", sa.Uuid(), nullable=True))
    op.add_column(
        "training_plans",
        sa.Column(
            "changes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "training_plans", sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_training_plans_parent_plan_id_training_plans"),
        "training_plans",
        "training_plans",
        ["parent_plan_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_training_plans_parent_plan_id"), "training_plans", ["parent_plan_id"])

    op.create_check_constraint(
        op.f("ck_training_plans_plan_source"), "training_plans", _in("source", _SOURCES)
    )
    op.drop_constraint(op.f("ck_training_plans_plan_status"), "training_plans", type_="check")
    op.create_check_constraint(
        op.f("ck_training_plans_plan_status"), "training_plans", _in("status", _NEW_STATUSES)
    )
    op.create_check_constraint(
        op.f("ck_training_plans_proposal_has_a_source"),
        "training_plans",
        "status NOT IN ('proposed', 'declined', 'expired') OR source <> 'generated'",
    )
    op.create_check_constraint(
        op.f("ck_training_plans_declined_is_decided"),
        "training_plans",
        "status <> 'declined' OR decided_at IS NOT NULL",
    )
    op.create_index(
        "uq_training_plans_one_proposal_per_member",
        "training_plans",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'proposed'"),
    )


def downgrade() -> None:
    op.drop_index("uq_training_plans_one_proposal_per_member", table_name="training_plans")
    # Rows the old status check would refuse. A session can't reference them (day_count is 0).
    op.execute("DELETE FROM training_plans WHERE status IN ('proposed', 'declined', 'expired')")
    op.drop_constraint(
        op.f("ck_training_plans_declined_is_decided"), "training_plans", type_="check"
    )
    op.drop_constraint(
        op.f("ck_training_plans_proposal_has_a_source"), "training_plans", type_="check"
    )
    op.drop_constraint(op.f("ck_training_plans_plan_status"), "training_plans", type_="check")
    op.create_check_constraint(
        op.f("ck_training_plans_plan_status"), "training_plans", _in("status", _OLD_STATUSES)
    )
    op.drop_constraint(op.f("ck_training_plans_plan_source"), "training_plans", type_="check")
    op.drop_index(op.f("ix_training_plans_parent_plan_id"), table_name="training_plans")
    op.drop_constraint(
        op.f("fk_training_plans_parent_plan_id_training_plans"),
        "training_plans",
        type_="foreignkey",
    )
    op.drop_column("training_plans", "decided_at")
    op.drop_column("training_plans", "changes")
    op.drop_column("training_plans", "parent_plan_id")
    op.drop_column("training_plans", "reason")
    op.drop_column("training_plans", "source")
