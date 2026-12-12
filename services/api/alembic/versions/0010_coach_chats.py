"""coach chats: coach_conversations, coach_messages, chat-storage consent (M4 S8, FR-09)

ADR-0014. Chats are stored only with the member's chat-storage consent, which is separate from
tracking consent (ADR-0011):

- `member_profiles.chat_storage_consent_at` / `chat_storage_consent_version`: both or neither.
- `member_profiles.chat_history_cleared_at`: when the member last deleted all saved chats; an
  answer that was in flight then is not saved (ADR-0014 §5).
- `coach_conversations`: per member, with the consent version it was started under.
- `coach_messages`: the member's message (with its idempotency key, unique per member) and the
  assistant's reply to it (`reply_to_id`, at most one per message), each exactly as shown; the
  reply's outcome, cited cues, the proposal it made (`proposal_plan_id`, SET NULL if the plan row
  ever goes) and metadata without text. `created_at` is indexed for the 90-day purge.
- Integrity in the schema, not only in the service: composite foreign keys put a message in a
  conversation of the same member (`(conversation_id, user_id)`) and a reply in the conversation
  of the message it answers (`(reply_to_id, conversation_id)`), each backed by a unique key.

Same posture as 0001 to 0008: RLS enabled with no policies and the Data API roles' grants revoked
(0007 already removes the defaults; the explicit REVOKE is belt and braces). Scoping: per member,
cascade on member deletion; nothing is gym-owned.

Downgrade drops both tables and the consent columns, which deletes every saved chat.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("coach_conversations", "coach_messages")

_REVOKE = """
DO $$
DECLARE r text; t text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      FOREACH t IN ARRAY ARRAY['coach_conversations', 'coach_messages'] LOOP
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
    op.add_column(
        "member_profiles",
        sa.Column("chat_storage_consent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "member_profiles",
        sa.Column("chat_storage_consent_version", sa.SmallInteger(), nullable=True),
    )
    op.add_column(
        "member_profiles",
        sa.Column("chat_history_cleared_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_member_profiles_chat_consent_both_or_neither"),
        "member_profiles",
        "(chat_storage_consent_at IS NULL) = (chat_storage_consent_version IS NULL)",
    )

    op.create_table(
        "coach_conversations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("consent_version", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_coach_conversations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coach_conversations")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_coach_conversations_id_user_id")),
    )
    op.create_index(op.f("ix_coach_conversations_user_id"), "coach_conversations", ["user_id"])

    op.create_table(
        "coach_messages",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", _enum("coach_role", "member", "assistant"), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "outcome",
            _enum(
                "coach_outcome",
                "answer",
                "proposal",
                "proposal_not_made",
                "routed",
                "unsupported",
                "fallback",
            ),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("reply_to_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_plan_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "cited_cues",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "reply_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(content) BETWEEN 1 AND 2400", name=op.f("ck_coach_messages_content_length")
        ),
        sa.CheckConstraint(
            "(role = 'member') = (outcome IS NULL)",
            name=op.f("ck_coach_messages_outcome_on_replies"),
        ),
        sa.CheckConstraint(
            "(role = 'member') = (idempotency_key IS NOT NULL)",
            name=op.f("ck_coach_messages_key_on_member_messages"),
        ),
        sa.CheckConstraint(
            "(role = 'assistant') = (reply_to_id IS NOT NULL)",
            name=op.f("ck_coach_messages_reply_has_parent"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id", "user_id"],
            ["coach_conversations.id", "coach_conversations.user_id"],
            name=op.f("fk_coach_messages_conversation_id_coach_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_coach_messages_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reply_to_id", "conversation_id"],
            ["coach_messages.id", "coach_messages.conversation_id"],
            name=op.f("fk_coach_messages_reply_to_id_coach_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_plan_id"],
            ["training_plans.id"],
            name=op.f("fk_coach_messages_proposal_plan_id_training_plans"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coach_messages")),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name=op.f("uq_coach_messages_user_id_idempotency_key")
        ),
        sa.UniqueConstraint("reply_to_id", name=op.f("uq_coach_messages_reply_to_id")),
        sa.UniqueConstraint(
            "id", "conversation_id", name=op.f("uq_coach_messages_id_conversation_id")
        ),
    )
    op.create_index(
        "ix_coach_messages_conversation_id_created_at",
        "coach_messages",
        ["conversation_id", "created_at"],
    )
    op.create_index("ix_coach_messages_created_at", "coach_messages", ["created_at"])
    op.create_index(op.f("ix_coach_messages_user_id"), "coach_messages", ["user_id"])
    op.create_index(
        op.f("ix_coach_messages_proposal_plan_id"), "coach_messages", ["proposal_plan_id"]
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(_REVOKE)


def downgrade() -> None:
    # Dropping the tables drops their RLS state, grants and indexes with them.
    op.drop_table("coach_messages")
    op.drop_table("coach_conversations")
    op.drop_constraint(
        op.f("ck_member_profiles_chat_consent_both_or_neither"), "member_profiles", type_="check"
    )
    op.drop_column("member_profiles", "chat_history_cleared_at")
    op.drop_column("member_profiles", "chat_storage_consent_version")
    op.drop_column("member_profiles", "chat_storage_consent_at")
