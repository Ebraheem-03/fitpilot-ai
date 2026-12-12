"""nutrition: member_nutrition_profiles, meal_plans, meal_plan_generation_claims (M4 S7, FR-08)

ADR-0013 §8. Same posture as 0001 to 0005: RLS enabled with no policies and the Data API roles'
grants revoked (0007 already removes the defaults; the explicit REVOKE is belt and braces). The
API (table owner) is the only intended client (ADR-0003).

- `member_nutrition_profiles` is separate from `member_profiles`: allergies are health data and
  live only here; training-plan generation never reads this table.
- `meal_plans` follows the training-plan lifecycle (ADR-0004 amendment): `version` per member, at
  most one `active` (partial unique index), `presentation` present exactly when not
  `needs_review`.
- `meal_plan_generation_claims`: one in-flight generation per member, no transaction held during
  the model call (as 0005).
- Scoping: all three are per member (`user_id`, cascade on member deletion); nothing is gym-owned.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("member_nutrition_profiles", "meal_plans", "meal_plan_generation_claims")

_REVOKE = """
DO $$
DECLARE r text; t text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      FOREACH t IN ARRAY ARRAY[
        'member_nutrition_profiles', 'meal_plans', 'meal_plan_generation_claims'
      ] LOOP
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', t, r);
      END LOOP;
    END IF;
  END LOOP;
END $$
"""

_NOW = sa.text("now()")


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def upgrade() -> None:
    op.create_table(
        "member_nutrition_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "dietary_pattern",
            _enum("dietary_pattern", "omnivore", "pescatarian", "vegetarian", "vegan", "halal"),
            nullable=False,
        ),
        sa.Column(
            "allergies",
            postgresql.ARRAY(sa.String(length=32)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "excluded_ingredients",
            postgresql.ARRAY(sa.String(length=64)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "budget_level", _enum("budget_level", "low", "moderate", "flexible"), nullable=False
        ),
        sa.Column("meals_per_day", sa.SmallInteger(), nullable=False),
        sa.Column("energy_target_kcal", sa.SmallInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint(
            "meals_per_day BETWEEN 2 AND 5",
            name=op.f("ck_member_nutrition_profiles_meals_per_day_range"),
        ),
        sa.CheckConstraint(
            "energy_target_kcal BETWEEN 500 AND 6000",
            name=op.f("ck_member_nutrition_profiles_energy_target_kcal_range"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_member_nutrition_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_member_nutrition_profiles")),
    )
    op.create_table(
        "meal_plans",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            _enum("meal_plan_status", "active", "needs_review", "superseded"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("draft", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("presentation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "generation_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "validation_issues",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_meal_plans_version_positive")),
        sa.CheckConstraint(
            "(status = 'needs_review') = (presentation IS NULL)",
            name=op.f("ck_meal_plans_presentation_unless_needs_review"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_meal_plans_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_meal_plans")),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name=op.f("uq_meal_plans_user_id_idempotency_key")
        ),
        sa.UniqueConstraint("user_id", "version", name=op.f("uq_meal_plans_user_id_version")),
    )
    op.create_index(
        "uq_meal_plans_one_active_per_member",
        "meal_plans",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "meal_plan_generation_claims",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "claimed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_meal_plan_generation_claims_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_meal_plan_generation_claims")),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(_REVOKE)


def downgrade() -> None:
    # Dropping the tables drops their RLS state and grants with them.
    op.drop_table("meal_plan_generation_claims")
    op.drop_index("uq_meal_plans_one_active_per_member", table_name="meal_plans")
    op.drop_table("meal_plans")
    op.drop_table("member_nutrition_profiles")
