"""Migration 0010 (M4 S8, ADR-0014): saved coaching chats and chat-storage consent.

Reversible; RLS on; the Data API roles get no grant on the new tables; the shape checks hold.
"""

import uuid

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import User
from tests.conftest import alembic_config

TABLES = ("coach_conversations", "coach_messages")


def _user(db: Session) -> uuid.UUID:
    user = uuid.uuid4()
    db.add(User(id=user))
    db.flush()
    return user


def _conversation(db: Session, user: uuid.UUID) -> uuid.UUID:
    cid: uuid.UUID = db.execute(
        text(
            "INSERT INTO coach_conversations (user_id, consent_version) VALUES (:u, 1) RETURNING id"
        ),
        {"u": user},
    ).scalar_one()
    return cid


def _message(db: Session, **values: object) -> uuid.UUID | None:
    row = {
        "role": "member",
        "content": "What is on Monday?",
        "outcome": None,
        "key": f"k-{uuid.uuid4()}",
        "reply_to": None,
        **values,
    }
    try:
        with db.begin_nested():
            mid: uuid.UUID = db.execute(
                text(
                    "INSERT INTO coach_messages (conversation_id, user_id, role, content, outcome, "
                    "idempotency_key, reply_to_id) VALUES (:c, :u, :role, :content, :outcome, "
                    ":key, :reply_to) RETURNING id"
                ),
                row,
            ).scalar_one()
    except IntegrityError:
        return None
    return mid


def test_0010_round_trips(db_url: str) -> None:
    cfg = alembic_config(db_url)
    eng = create_engine(db_url)
    try:
        command.downgrade(cfg, "0009")
        with eng.connect() as conn:
            tables = set(
                conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
            )
            columns = set(
                conn.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'member_profiles'"
                    )
                )
            )
        assert not tables & set(TABLES)
        assert not {c for c in columns if c.startswith("chat_")}
    finally:
        command.upgrade(cfg, "head")
        eng.dispose()


def test_rls_is_on_for_the_chat_tables(db: Session) -> None:
    rows = db.execute(
        text("SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(:t)"),
        {"t": list(TABLES)},
    ).all()
    assert sorted(rows) == [(t, True) for t in sorted(TABLES)]


def test_data_api_roles_get_no_grant_on_the_chat_tables(db_url: str) -> None:
    """Simulates Supabase's roles and their default grants, reruns 0010, checks the ACL."""
    cfg = alembic_config(db_url)
    eng = create_engine(db_url, isolation_level="AUTOCOMMIT")
    created: list[str] = []
    try:
        with eng.connect() as conn:
            for role in ("anon", "authenticated"):
                if not conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}):
                    conn.execute(text(f"CREATE ROLE {role} NOLOGIN"))
                    created.append(role)
                conn.execute(
                    text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {role}")
                )
        command.downgrade(cfg, "0009")
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            grants = conn.execute(
                text(
                    "SELECT table_name, grantee FROM information_schema.role_table_grants "
                    "WHERE table_name = ANY(:t) AND grantee IN ('anon', 'authenticated')"
                ),
                {"t": list(TABLES)},
            ).all()
        assert grants == []
    finally:
        with eng.connect() as conn:
            for role in ("anon", "authenticated"):
                if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}):
                    conn.execute(
                        text(
                            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES "
                            f"FROM {role}"
                        )
                    )
            for role in created:
                conn.execute(text(f"DROP OWNED BY {role}"))
                conn.execute(text(f"DROP ROLE {role}"))
        eng.dispose()


def test_shape_checks(db: Session) -> None:
    user = _user(db)
    c = _conversation(db, user)
    asked = _message(db, c=c, u=user)
    assert asked is not None
    # a member message has a key and no outcome; a reply has a parent, an outcome and no key
    assert _message(db, c=c, u=user, outcome="answer") is None
    assert _message(db, c=c, u=user, key=None) is None
    assert _message(db, c=c, u=user, content="") is None
    reply = dict(role="assistant", content="Monday is a full-body day.", key=None)
    assert _message(db, c=c, u=user, **reply, outcome="answer") is None  # no parent
    assert _message(db, c=c, u=user, **reply, outcome="answer", reply_to=asked) is not None
    # one reply per member message; one message per key per member
    assert _message(db, c=c, u=user, **reply, outcome="answer", reply_to=asked) is None
    first_key = db.scalar(
        text("SELECT idempotency_key FROM coach_messages WHERE id = :i"), {"i": asked}
    )
    assert _message(db, c=c, u=user, key=first_key) is None
    assert _message(db, c=c, u=user, outcome=None, key=f"k-{uuid.uuid4()}") is not None


def test_a_message_belongs_to_its_members_conversation(db: Session) -> None:
    """Composite FK (conversation_id, user_id): no row can file a message under another member's
    conversation, whatever the service does."""
    mine, theirs = _user(db), _user(db)
    c = _conversation(db, mine)
    assert _message(db, c=c, u=theirs) is None
    assert _message(db, c=c, u=mine) is not None


def test_a_reply_belongs_to_the_same_conversation(db: Session) -> None:
    """Composite FK (reply_to_id, conversation_id): a reply sits in its message's conversation."""
    user = _user(db)
    first, second = _conversation(db, user), _conversation(db, user)
    asked = _message(db, c=first, u=user)
    reply = dict(role="assistant", content="Monday is a full-body day.", key=None, outcome="answer")
    assert _message(db, c=second, u=user, **reply, reply_to=asked) is None
    assert _message(db, c=first, u=user, **reply, reply_to=asked) is not None


def test_consent_columns_are_both_or_neither(db: Session) -> None:
    user = _user(db)
    db.execute(
        text("INSERT INTO member_profiles (user_id, primary_goal) VALUES (:u, 'strength')"),
        {"u": user},
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text("UPDATE member_profiles SET chat_storage_consent_version = 1 WHERE user_id = :u"),
            {"u": user},
        )


def test_member_deletion_removes_their_chats(db: Session) -> None:
    user = _user(db)
    c = _conversation(db, user)
    assert _message(db, c=c, u=user) is not None
    db.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})
    left = db.scalar(
        text(
            "SELECT (SELECT count(*) FROM coach_conversations WHERE user_id = :u) + "
            "(SELECT count(*) FROM coach_messages WHERE user_id = :u)"
        ),
        {"u": user},
    )
    assert left == 0
