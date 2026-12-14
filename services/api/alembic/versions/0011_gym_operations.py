"""gym operations: join codes, trainer assignments, audit trail, escalations (M5 S1, FR-11, FR-01)

ADR-0016 §1, §2, §4-§6. What this adds:

- `gyms.join_code`: what a member types to join (ADR-0016 §1). 10 characters from an alphabet
  without look-alikes (no 0/O, 1/I/L), so it is URL-safe and easy to read out; unique, rotatable by
  the gym's admin. Existing gyms get a random one here.
- `gym_memberships.display_name` (1-40 characters, the name the member chose for that gym; null
  for rows from before this migration) and `sharing_consented_at` (when the member agreed that the
  gym's trainers may see their plan, workout summaries and progress; null = no trainer access).
- `trainer_assignments`: which trainer looks after which member in a gym. Both people must be
  members of that gym: composite foreign keys onto `gym_memberships (gym_id, user_id)` with ON
  DELETE CASCADE, so leaving a gym (deleting the membership) removes the assignment at once and
  the trainer loses access in the same statement (ADR-0016 §1). The history of who was assigned
  when stays in `audit_events`. At most one ACTIVE (`ended_at IS NULL`) assignment per
  (gym, member), a partial unique index; `(trainer_id, gym_id)` is indexed for "my members".
- `audit_events` (ADR-0016 §6): append-only. Actor, target and gym are stored as plain ids WITHOUT
  foreign keys. Reason: the trail must outlive the people and gyms it mentions. A cascade would
  delete history, and SET NULL would need an UPDATE, which the append-only trigger refuses (so
  deleting a user or gym would fail). Plain ids are pseudonymous (ADR-0007 keeps names and emails
  out of our DB), so a deleted user's rows say nothing about who they were. `metadata` holds ids
  and codes only (checked by `services/gym_operations/audit.py`); a CHECK keeps it a JSON object.
  Append-only is enforced twice: UPDATE, DELETE and TRUNCATE privileges are revoked from PUBLIC,
  the Data API roles and the migrating role itself (which the API connects as; an owner can
  re-grant itself, so this is intent, not a wall), and BEFORE UPDATE/DELETE (row) and BEFORE
  TRUNCATE (statement) triggers raise, which binds every role short of disabling triggers.
- `escalations` (ADR-0016 §5): human review requests. Keyed to the membership with a composite
  foreign key `(gym_id, member_id)` ON DELETE CASCADE, so leaving the gym (or deleting the account,
  which cascades to the membership) deletes the member's escalations and their notes. At most one
  unresolved (`open` or `acknowledged`) `member_request` per member and gym (partial unique
  index): asking again while a request is in hand is the same request. `plan_id` and
  `resolved_by` are SET NULL if the plan or user goes. Notes are at most 280 characters.
- `training_plans.source` accepts `trainer` (ADR-0016 §4). Enums here are VARCHAR + CHECK
  (`app/models/base.py::str_enum`), not native Postgres enums, so this replaces the CHECK; no
  `ALTER TYPE ... ADD VALUE` and none of its transaction rules apply.

Same posture as 0001-0010: RLS enabled with no policies on the new tables and the Data API roles'
grants revoked (0007 removed the defaults; the explicit REVOKE is belt and braces).

Downgrade drops the three tables (the audit trail and every escalation are lost), the new columns
and the join codes. Plan versions made by a trainer are kept but relabelled `member_modification`,
the only applied-change source the old CHECK knows, with
`generation_metadata.source_before_downgrade = "trainer"` so the authorship isn't lost.

Revision ID: 0011
Revises: 0010
"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("trainer_assignments", "audit_events", "escalations")

# Mirrors app/models/gym.py (a migration must not import the app).
JOIN_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 10
JOIN_CODE_PATTERN = "^[A-HJ-KM-NP-Z2-9]{10}$"

_OLD_SOURCES = ("generated", "member_modification", "adjustment_rule", "assistant")
_NEW_SOURCES = (*_OLD_SOURCES, "trainer")

_REVOKE = """
DO $$
DECLARE r text; t text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      FOREACH t IN ARRAY ARRAY['trainer_assignments', 'audit_events', 'escalations'] LOOP
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', t, r);
      END LOOP;
    END IF;
  END LOOP;
END $$
"""

_APPEND_ONLY_FUNCTION = """
CREATE FUNCTION audit_events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$
"""

_NOW = sa.text("now()")


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _join_code() -> str:
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


def upgrade() -> None:
    # --- gyms.join_code ----------------------------------------------------------------------
    op.add_column("gyms", sa.Column("join_code", sa.String(length=16), nullable=True))
    conn = op.get_bind()
    for gym_id in conn.scalars(sa.text("SELECT id FROM gyms")).all():
        conn.execute(
            sa.text("UPDATE gyms SET join_code = :c WHERE id = :g"),
            {"c": _join_code(), "g": gym_id},
        )
    op.alter_column("gyms", "join_code", nullable=False)
    op.create_unique_constraint(op.f("uq_gyms_join_code"), "gyms", ["join_code"])
    op.create_check_constraint(
        op.f("ck_gyms_join_code_format"), "gyms", f"join_code ~ '{JOIN_CODE_PATTERN}'"
    )

    # --- gym_memberships ---------------------------------------------------------------------
    op.add_column("gym_memberships", sa.Column("display_name", sa.String(length=40), nullable=True))
    op.add_column(
        "gym_memberships",
        sa.Column("sharing_consented_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_gym_memberships_display_name_length"),
        "gym_memberships",
        "display_name IS NULL OR char_length(btrim(display_name)) BETWEEN 1 AND 40",
    )

    # --- trainer_assignments -----------------------------------------------------------------
    op.create_table(
        "trainer_assignments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("trainer_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("trainer_id <> member_id", name=op.f("ck_trainer_assignments_not_self")),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= created_at",
            name=op.f("ck_trainer_assignments_ends_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["gym_id", "trainer_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_trainer_assignments_trainer_membership",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["gym_id", "member_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_trainer_assignments_member_membership",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trainer_assignments")),
    )
    op.create_index(
        "uq_trainer_assignments_one_active_per_member",
        "trainer_assignments",
        ["gym_id", "member_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        op.f("ix_trainer_assignments_trainer_id_gym_id"),
        "trainer_assignments",
        ["trainer_id", "gym_id"],
    )
    op.create_index(
        op.f("ix_trainer_assignments_member_id_gym_id"),
        "trainer_assignments",
        ["member_id", "gym_id"],
    )

    # --- audit_events ------------------------------------------------------------------------
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column(
            "actor_role",
            _enum("audit_actor_role", "member", "trainer", "gym_admin", "platform_admin", "system"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(actor_role = 'system') = (actor_id IS NULL)",
            name=op.f("ck_audit_events_system_has_no_actor"),
        ),
        sa.CheckConstraint(
            "action ~ '^[a-z][a-z_]*(\\.[a-z][a-z_]*)+$'", name=op.f("ck_audit_events_action_code")
        ),
        sa.CheckConstraint(
            "target_type ~ '^[a-z][a-z_]*$'", name=op.f("ck_audit_events_target_type_code")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(metadata) = 'object'", name=op.f("ck_audit_events_metadata_object")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_gym_id_created_at"), "audit_events", ["gym_id", "created_at"]
    )
    op.create_index(
        op.f("ix_audit_events_target_type_target_id"), "audit_events", ["target_type", "target_id"]
    )
    op.execute(_APPEND_ONLY_FUNCTION)
    op.execute(
        "CREATE TRIGGER audit_events_no_update_or_delete BEFORE UPDATE OR DELETE ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()"
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()"
    )
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_events FROM PUBLIC, CURRENT_USER")

    # --- escalations -------------------------------------------------------------------------
    op.create_table(
        "escalations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source",
            _enum("escalation_source", "plan_needs_review", "member_request", "trainer"),
            nullable=False,
        ),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("note", sa.String(length=280), nullable=True),
        sa.Column(
            "status",
            _enum("escalation_status", "open", "acknowledged", "resolved"),
            server_default="open",
            nullable=False,
        ),
        sa.Column("resolution_code", sa.String(length=64), nullable=True),
        sa.Column("resolution_note", sa.String(length=280), nullable=True),
        sa.Column("plan_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "reason_code ~ '^[a-z][a-z0-9_]*(\\.[a-z0-9_]+)*$'",
            name=op.f("ck_escalations_reason_code_format"),
        ),
        sa.CheckConstraint(
            "resolution_code IS NULL OR resolution_code ~ '^[a-z][a-z0-9_]*(\\.[a-z0-9_]+)*$'",
            name=op.f("ck_escalations_resolution_code_format"),
        ),
        sa.CheckConstraint(
            "note IS NULL OR char_length(btrim(note)) BETWEEN 1 AND 280",
            name=op.f("ck_escalations_note_length"),
        ),
        sa.CheckConstraint(
            "resolution_note IS NULL OR char_length(btrim(resolution_note)) BETWEEN 1 AND 280",
            name=op.f("ck_escalations_resolution_note_length"),
        ),
        sa.CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)",
            name=op.f("ck_escalations_resolved_has_time"),
        ),
        sa.CheckConstraint(
            "(status = 'resolved') = (resolution_code IS NOT NULL)",
            name=op.f("ck_escalations_resolved_has_code"),
        ),
        sa.CheckConstraint(
            "resolution_note IS NULL OR status = 'resolved'",
            name=op.f("ck_escalations_resolution_note_when_resolved"),
        ),
        sa.ForeignKeyConstraint(
            ["gym_id", "member_id"],
            ["gym_memberships.gym_id", "gym_memberships.user_id"],
            name="fk_escalations_member_membership",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["training_plans.id"],
            name=op.f("fk_escalations_plan_id_training_plans"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["users.id"],
            name=op.f("fk_escalations_resolved_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_escalations")),
    )
    op.create_index(op.f("ix_escalations_gym_id_status"), "escalations", ["gym_id", "status"])
    op.create_index(op.f("ix_escalations_member_id_gym_id"), "escalations", ["member_id", "gym_id"])
    op.create_index(op.f("ix_escalations_plan_id"), "escalations", ["plan_id"])
    op.create_index(op.f("ix_escalations_resolved_by"), "escalations", ["resolved_by"])
    op.create_index(
        "uq_escalations_one_unresolved_member_request",
        "escalations",
        ["gym_id", "member_id"],
        unique=True,
        postgresql_where=sa.text("source = 'member_request' AND status <> 'resolved'"),
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(_REVOKE)

    # --- plan_source gains 'trainer' ---------------------------------------------------------
    op.drop_constraint(op.f("ck_training_plans_plan_source"), "training_plans", type_="check")
    op.create_check_constraint(
        op.f("ck_training_plans_plan_source"), "training_plans", _in("source", _NEW_SOURCES)
    )


def downgrade() -> None:
    op.execute(
        "UPDATE training_plans SET source = 'member_modification', "
        "generation_metadata = generation_metadata || "
        """'{"source_before_downgrade": "trainer"}'::jsonb """
        "WHERE source = 'trainer'"
    )
    op.drop_constraint(op.f("ck_training_plans_plan_source"), "training_plans", type_="check")
    op.create_check_constraint(
        op.f("ck_training_plans_plan_source"), "training_plans", _in("source", _OLD_SOURCES)
    )

    # Dropping a table drops its indexes, triggers, RLS state and grants with it.
    op.drop_table("escalations")
    op.drop_table("audit_events")
    op.execute("DROP FUNCTION audit_events_append_only()")
    op.drop_table("trainer_assignments")

    op.drop_constraint(
        op.f("ck_gym_memberships_display_name_length"), "gym_memberships", type_="check"
    )
    op.drop_column("gym_memberships", "sharing_consented_at")
    op.drop_column("gym_memberships", "display_name")

    op.drop_constraint(op.f("ck_gyms_join_code_format"), "gyms", type_="check")
    op.drop_constraint(op.f("uq_gyms_join_code"), "gyms", type_="unique")
    op.drop_column("gyms", "join_code")
