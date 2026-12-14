"""M5 S7: the 90-day chat purge runs at API start and then every 24 h (FR-09, ADR-0014 §6), can't
crash the app, logs counts only, and has an ops CLI (`python -m app.jobs.purge_chats`)."""

import asyncio
import logging
import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import main as app_main
from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.jobs import purge_chats
from app.models import CoachConversationRecord, CoachMessageRecord, CoachRole, User
from app.services.coaching.retention import Purged

SECRET = "a message nobody may log"  # noqa: S105 - not a password


def _chat(db: Session, age: timedelta) -> uuid.UUID:
    user = User(id=uuid.uuid4())
    db.add(user)
    db.flush()
    old = datetime.now(UTC) - age
    conversation = CoachConversationRecord(
        user_id=user.id, consent_version=1, created_at=old, updated_at=old
    )
    db.add(conversation)
    db.flush()
    db.add(
        CoachMessageRecord(
            conversation_id=conversation.id,
            user_id=user.id,
            role=CoachRole.member,
            content=SECRET,
            idempotency_key=f"msg-{uuid.uuid4()}",
            created_at=old,
        )
    )
    db.flush()
    return conversation.id


def _sessions(db: Session) -> purge_chats.SessionFactory:
    @contextmanager
    def factory() -> Iterator[Session]:
        yield db

    return factory


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(JsonFormatter().format(r) for r in caplog.records)


def test_a_tick_purges_expired_chats_and_logs_counts_only(
    db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    expired = _chat(db, timedelta(days=91))
    recent = _chat(db, timedelta(days=1))
    with caplog.at_level(logging.INFO):
        purged = purge_chats.purge_tick(_sessions(db))
    assert purged is not None and purged.messages >= 1 and purged.conversations >= 1
    assert db.get(CoachConversationRecord, expired) is None
    assert db.get(CoachConversationRecord, recent) is not None
    logs = _logged(caplog)
    assert '"event": "coach.purged"' in logs and SECRET not in logs


def test_a_failing_tick_is_logged_and_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> AbstractContextManager[Session]:
        raise RuntimeError(f"connection to db failed: {SECRET}")

    with caplog.at_level(logging.INFO):
        assert purge_chats.purge_tick(broken) is None
    logs = _logged(caplog)
    assert '"event": "coach.purge_failed"' in logs and '"error": "RuntimeError"' in logs
    assert SECRET not in logs  # the exception text may hold a DSN or data: class name only


def test_the_loop_purges_at_once_then_every_interval_and_survives_failures() -> None:
    ticks: list[str] = []
    sleeps: list[float] = []

    def tick() -> Purged | None:
        ticks.append("tick")
        return None if len(ticks) == 2 else Purged(0, 0)  # the second one failed

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError  # shutdown

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(purge_chats.purge_loop(86_400, tick=tick, sleep=fake_sleep))
    assert ticks == ["tick"] * 3  # the first one before any sleep: at start
    assert sleeps == [86_400, purge_chats.RETRY_AFTER_FAILURE_S, 86_400]  # sooner after a failure


def test_the_default_tick_never_raises_into_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(db: Session) -> Purged:
        raise RuntimeError("db down")

    @contextmanager
    def no_db() -> Iterator[Session]:
        yield None  # type: ignore[misc]

    monkeypatch.setattr(purge_chats, "purge_expired_messages", boom)
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            purge_chats.purge_loop(60, tick=lambda: purge_chats.purge_tick(no_db), sleep=fake_sleep)
        )
    assert sleeps == [60, 60]  # failures retry after min(interval, an hour)


@pytest.mark.parametrize("enabled", [True, False])
def test_the_lifespan_starts_and_stops_the_loop(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    started: list[float] = []
    cancelled: list[bool] = []

    async def fake_loop(interval_s: float) -> None:
        started.append(interval_s)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    settings = Settings(chat_purge_enabled=enabled, chat_purge_interval_s=3600)
    monkeypatch.setattr(app_main, "purge_loop", fake_loop)
    monkeypatch.setattr(app_main, "get_settings", lambda: settings)
    with TestClient(app_main.app) as client:
        assert client.get("/health").status_code == 200
    assert started == ([3600] if enabled else [])
    assert cancelled == ([True] if enabled else [])


def test_tests_run_without_the_background_purge() -> None:
    assert Settings().chat_purge_enabled is False  # tests/conftest.py sets CHAT_PURGE_ENABLED


def test_the_cli_reports_counts_and_fails_on_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(purge_chats, "purge_tick", lambda: Purged(3, 1))
    assert purge_chats.main() == 0
    assert "purged 3 messages and 1 conversations" in capsys.readouterr().out
    monkeypatch.setattr(purge_chats, "purge_tick", lambda: None)
    assert purge_chats.main() == 1
