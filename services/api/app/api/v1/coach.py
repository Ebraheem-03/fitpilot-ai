"""/coach (FR-09, ADR-0014, blueprint §7). Thin: parse, call the service, map errors to HTTP.

- `GET|PUT|DELETE /coach/consent`: chat-storage consent (separate from tracking consent).
- `POST /coach/messages` (Idempotency-Key required): the member's message and the assistant's
  reply. Stored only with consent. 200 always; a repeated key replays (`Idempotent-Replayed`).
- `GET /coach/conversations`, `GET|DELETE /coach/conversations/{id}`,
  `DELETE /coach/conversations`: the member's saved chats (90-day retention).

Error bodies are `{"detail": {"code": ..., "message": ...}}`: `profile_required` (409),
`chat_consent_required` (409), `idempotency_key_reused` (409: the key was used for another
message, or for one past retention), `conversation_not_found` (404), `coach_limit_reached` (429 +
Retry-After), `coach_busy` (503 + Retry-After), `ai_unavailable` (503).
"""

import math
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.core.config import Settings, get_settings
from app.schemas.coach import (
    ChatConsentGrant,
    ChatConsentStatus,
    CoachConversation,
    CoachConversationSummary,
    CoachMessageRequest,
    CoachReply,
)
from app.schemas.workout_session import IDEMPOTENCY_KEY_PATTERN
from app.services.coaching import service as coach
from app.services.coaching.limits import (
    MessageLimiter,
    ReplayCache,
    get_message_limiter,
    get_replay_cache,
)
from app.services.llm import LLMBusy, LLMClient, LLMUnavailable, get_llm_client

# A message is at most 1,000 characters (≤ 4 KB as UTF-8 plus JSON); refuse far larger bodies.
MAX_BODY_BYTES = 8192
router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))

LLM = Annotated[LLMClient, Depends(get_llm_client)]
Limiter = Annotated[MessageLimiter, Depends(get_message_limiter)]
Replays = Annotated[ReplayCache, Depends(get_replay_cache)]
IdempotencyKeyHeader = Annotated[
    str, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)
]
DEFAULT_BUSY_RETRY_S = 60


def _error(
    status_code: int, code: str, message: str, headers: dict[str, str] | None = None
) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message}, headers=headers)


def _profile_required() -> HTTPException:
    return _error(status.HTTP_409_CONFLICT, "profile_required", "Create your profile first")


def _not_found() -> HTTPException:
    return _error(status.HTTP_404_NOT_FOUND, "conversation_not_found", "Conversation not found")


# --- consent ------------------------------------------------------------------------------------


@router.get("/consent", response_model=ChatConsentStatus)
def read_consent(user: CurrentUser, db: DbSession) -> ChatConsentStatus:
    try:
        return coach.consent_status(db, user)
    except coach.ProfileRequired as e:
        raise _profile_required() from e


@router.put("/consent", response_model=ChatConsentStatus)
def grant_consent(body: ChatConsentGrant, user: CurrentUser, db: DbSession) -> ChatConsentStatus:
    """Agree to saving coaching chats (ADR-0014 §1). The server sets the timestamp."""
    try:
        return coach.grant_consent(db, user, body.version)
    except coach.ProfileRequired as e:
        raise _profile_required() from e


@router.delete("/consent", response_model=ChatConsentStatus)
def withdraw_consent(user: CurrentUser, db: DbSession) -> ChatConsentStatus:
    """New messages are no longer saved. Saved conversations stay until deleted or expired."""
    try:
        return coach.withdraw_consent(db, user)
    except coach.ProfileRequired as e:
        raise _profile_required() from e


# --- messages -----------------------------------------------------------------------------------


@router.post(
    "/messages",
    response_model=CoachReply,
    responses={
        404: {"description": "conversation_not_found"},
        409: {"description": "profile_required, chat_consent_required or idempotency_key_reused"},
        429: {"description": "coach_limit_reached (with Retry-After)"},
        503: {"description": "coach_busy (with Retry-After) or ai_unavailable"},
    },
)
def send_message(
    body: CoachMessageRequest,
    user: CurrentUser,
    db: DbSession,
    llm: LLM,
    limiter: Limiter,
    replays: Replays,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: IdempotencyKeyHeader,
) -> Any:
    """Ask the assistant. The reply is grounded in the caller's profile, plan and saved workouts.
    A plan change is only ever a proposal the member accepts on the plan page: see
    `assistant_message.outcome` and `proposal`. `stored` says whether the exchange was saved."""
    try:
        sent = coach.send_message(
            db,
            user,
            body,
            idempotency_key,
            llm,
            limiter=limiter,
            replays=replays,
            max_per_day=settings.coach_messages_per_day,
            plan_modifications_per_day=settings.plan_modifications_per_day,
        )
    except coach.ProfileRequired as e:
        raise _profile_required() from e
    except coach.ChatConsentRequired as e:
        raise _error(
            status.HTTP_409_CONFLICT,
            "chat_consent_required",
            "Saving chats is off, so there is no saved conversation to continue.",
        ) from e
    except coach.ConversationNotFound as e:
        raise _not_found() from e
    except coach.IdempotencyKeyReused as e:
        raise _error(
            status.HTTP_409_CONFLICT,
            "idempotency_key_reused",
            "That Idempotency-Key was already used for another message.",
        ) from e
    except coach.CoachLimitReached as e:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "coach_limit_reached",
            "You have reached today's limit for messages to the coach. Try again later.",
            {"Retry-After": str(e.retry_after_s)},
        ) from e
    except LLMBusy as e:
        retry = math.ceil(e.retry_after_s) if e.retry_after_s else DEFAULT_BUSY_RETRY_S
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "coach_busy",
            "The coach is busy right now. Try again later.",
            {"Retry-After": str(retry)},
        ) from e
    except LLMUnavailable as e:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "ai_unavailable",
            "The coach is unavailable right now.",
        ) from e
    if sent.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return sent.reply


# --- conversations ------------------------------------------------------------------------------


@router.get("/conversations", response_model=list[CoachConversationSummary])
def list_conversations(user: CurrentUser, db: DbSession) -> list[CoachConversationSummary]:
    """The caller's saved conversations with a message in the last 90 days, newest first."""
    return coach.list_conversations(db, user)


@router.delete("/conversations", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_conversations(user: CurrentUser, db: DbSession) -> Response:
    coach.delete_all_conversations(db, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/conversations/{conversation_id}", response_model=CoachConversation)
def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> CoachConversation:
    try:
        return coach.get_conversation(db, user, conversation_id)
    except coach.ConversationNotFound as e:
        raise _not_found() from e


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    try:
        coach.delete_conversation(db, user, conversation_id)
    except coach.ConversationNotFound as e:
        raise _not_found() from e
    return Response(status_code=status.HTTP_204_NO_CONTENT)
