"""The coaching assistant for the calling member (FR-09, ADR-0014).

Scoping: every read and write goes through the member's own id; another member's conversation is
"not found".

`send_message`:
1. Same Idempotency-Key ⇒ the stored exchange, or the unstored reply still in process memory; no
   model call, no second proposal.
2. Profile required. A `conversation_id` needs chat-storage consent and must be the member's.
3. Per-member daily message cap (in process).
4. Context for this member only (context.py), then the transaction is closed: no DB connection is
   held during the model call.
5. Router → one structured call → validate → repair once → fallback (generator.py). A validated
   `propose_plan_change` runs S5's `propose_modification(source=assistant, apply=False)` with a
   key derived from the message key, so a retry replays the same proposal.
6. Unless the safety router answered (then nothing is kept anywhere, and the exchange is only
   counted, never logged), the member's message and the reply are stored together if, under a FOR
   SHARE lock on the profile row: consent is still given, no delete-all happened since the request
   started, and a continued conversation still exists. Otherwise the reply goes to the in-memory
   replay cache only.

The same Idempotency-Key with a different message (or another conversation), or a key whose
exchange is past retention, is `IdempotencyKeyReused` (409).

Logging (FR-13, ADR-0014 §8): every record carries the member id, so what a reply was must not
be readable next to it. Each reply logs one identical, field-less `coach.replied` with the ids;
its outcome, intent, attempts, tokens and the model's `llm.call` records are logged UNLINKED (no
member, no request id), and an exchange the safety router answered is only counted
(`privacy_counters["coach.not_answered"]`, aggregated hourly), with no per-event record at all.
Never message text, prompts, model output, the routing category or idempotency keys.
"""

import hashlib
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import log_event, privacy_counters, unlinked
from app.models import (
    CoachConversationRecord,
    CoachMessageRecord,
    CoachOutcome,
    CoachRole,
    MemberProfile,
    PlanSource,
    User,
)
from app.repositories import coach as repo
from app.repositories import profiles
from app.repositories import training_plans as plans_repo
from app.schemas.coach import (
    CHAT_CONSENT_VERSION,
    MESSAGES_PER_CONVERSATION,
    MIN_CHAT_CONSENT_VERSION,
    PREVIEW_LENGTH,
    ChatConsentStatus,
    CitedCue,
    CoachConversation,
    CoachConversationSummary,
    CoachMessage,
    CoachMessageRequest,
    CoachProposal,
    CoachProposalError,
    CoachReply,
)
from app.schemas.exercise import ExerciseContract
from app.schemas.plan import PlanEdit
from app.services.catalog import load_catalog
from app.services.coaching import fake_coach  # noqa: F401  (registers the fake responder)
from app.services.coaching.compose import (
    AssistantReply,
    ProposalExecutor,
    ProposalMade,
    ProposalRefused,
    ProposalResult,
)
from app.services.coaching.context import (
    MAX_SESSIONS,
    CoachContext,
    digest_sessions,
    history_messages,
)
from app.services.coaching.generator import CoachDraft, answer_message
from app.services.coaching.limits import MessageLimiter, ReplayCache
from app.services.llm import LLMBusy, LLMClient, LLMUnavailable, Message
from app.services.plans import modification
from app.services.plans import service as plans
from app.services.plans.inputs import PlanInputs

logger = logging.getLogger("fitpilot.coach")

RETENTION = timedelta(days=90)
MAX_CONVERSATIONS = 50


class ProfileRequired(Exception):
    pass


class ConversationNotFound(Exception):
    pass


class ChatConsentRequired(Exception):
    """A saved conversation was named, but the member has no chat-storage consent."""


class IdempotencyKeyReused(Exception):
    """The key was used for another message, or for one now past retention."""


class CoachLimitReached(Exception):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("coach message limit reached")
        self.retry_after_s = retry_after_s


def _now() -> datetime:
    return datetime.now(UTC)


def _since(now: datetime | None = None) -> datetime:
    return (now or _now()) - RETENTION


# --- consent ------------------------------------------------------------------------------------


def consent_active(profile: MemberProfile | None) -> bool:
    return (
        profile is not None
        and profile.chat_storage_consent_at is not None
        and (profile.chat_storage_consent_version or 0) >= MIN_CHAT_CONSENT_VERSION
    )


def _status(profile: MemberProfile) -> ChatConsentStatus:
    return ChatConsentStatus(
        consented_at=profile.chat_storage_consent_at,
        version=profile.chat_storage_consent_version,
        current_version=CHAT_CONSENT_VERSION,
        active=consent_active(profile),
    )


def _own_profile(db: Session, user: User) -> MemberProfile:
    profile = profiles.get(db, user.id)
    if profile is None:
        raise ProfileRequired
    return profile


def consent_status(db: Session, user: User) -> ChatConsentStatus:
    return _status(_own_profile(db, user))


def grant_consent(db: Session, user: User, version: int) -> ChatConsentStatus:
    """Agree to `version` of the copy. Repeating it keeps the original timestamp."""
    profile = _own_profile(db, user)
    if profile.chat_storage_consent_at is None or profile.chat_storage_consent_version != version:
        profiles.update(
            db,
            profile,
            {"chat_storage_consent_at": _now(), "chat_storage_consent_version": version},
        )
        db.commit()
        db.refresh(profile)
    log_event(logger, "coach.consent_granted", version=version)
    return _status(profile)


def withdraw_consent(db: Session, user: User) -> ChatConsentStatus:
    """Stop saving new messages. Saved conversations stay until deleted or expired."""
    profile = _own_profile(db, user)
    if profile.chat_storage_consent_at is not None:
        profiles.update(
            db, profile, {"chat_storage_consent_at": None, "chat_storage_consent_version": None}
        )
        db.commit()
        db.refresh(profile)
    log_event(logger, "coach.consent_withdrawn")
    return _status(profile)


# --- messages -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sent:
    reply: CoachReply
    replayed: bool


def proposal_key(idempotency_key: str) -> str:
    """The S5 key of the proposal a message may make: same message key, same proposal."""
    return "coach-" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:56]


def _executor(db: Session, user: User, key: str, max_per_day: int) -> ProposalExecutor:
    def propose(edits: Sequence[PlanEdit], reason: str) -> ProposalResult:
        try:
            result = modification.propose_modification(
                db,
                user,
                edits=edits,
                source=PlanSource.assistant,
                reason=reason,
                idempotency_key=proposal_key(key),
                apply=False,
                max_per_day=max_per_day,
            )
        except modification.PlanChangeRejected as e:
            return ProposalRefused("plan_change_invalid", tuple(e.issues))
        except modification.ProposalPending:
            return ProposalRefused("proposal_pending")
        except modification.ModificationLimitReached:
            return ProposalRefused("modification_limit_reached")
        except (plans.PlanNotFound, plans.ProfileRequired):
            return ProposalRefused("no_active_plan")
        except (modification.ModificationError, ValueError) as e:
            # anything else S5 refuses (e.g. the derived key was used for another change, or an
            # empty reason): no proposal, said honestly, never a 500
            db.rollback()
            log_event(logger, "coach.proposal_failed", logging.WARNING, error=type(e).__name__)
            return ProposalRefused("proposal_failed")
        record = result.plan
        return ProposalMade(record.id, record.version, record.status.value, result.replayed)

    return propose


def load_context(
    db: Session,
    user_id: uuid.UUID,
    profile: MemberProfile,
    conversation: CoachConversationRecord | None,
    now: datetime,
) -> CoachContext:
    """Everything the assistant may know about this member (context.py), and nothing else."""
    active = plans_repo.get_active(db, user_id)
    pending = plans_repo.get_pending_proposal(db, user_id)
    digests, cues = digest_sessions(repo.recent_completed_sessions(db, user_id, MAX_SESSIONS))
    history: tuple[Message, ...] = ()
    if conversation is not None:
        rows = repo.messages(db, user_id, conversation.id, _since(now), MESSAGES_PER_CONVERSATION)
        history = history_messages([(m.role.value, m.content) for m in rows])
    return CoachContext(
        inputs=PlanInputs.from_profile(profile),
        plan=plans.plan_of(active) if active is not None else None,
        plan_version=active.version if active is not None else None,
        pending_proposal_version=pending.version if pending is not None else None,
        sessions=digests,
        cues=cues,
        history=history,
    )


def _same_request(
    request: CoachMessageRequest, message: str, conversation_id: uuid.UUID | None
) -> bool:
    """Is this the request the stored (or remembered) reply answered? The first message of a new
    conversation is sent without an id, so a retry without one matches the conversation it made."""
    return request.message == message and (
        request.conversation_id is None or request.conversation_id == conversation_id
    )


def send_message(
    db: Session,
    user: User,
    request: CoachMessageRequest,
    idempotency_key: str,
    client: LLMClient,
    *,
    limiter: MessageLimiter,
    replays: ReplayCache,
    max_per_day: int,
    plan_modifications_per_day: int = 30,
    catalogue: Mapping[str, ExerciseContract] | None = None,
) -> Sent:
    user_id = user.id
    now = _now()
    stored = repo.exchange_by_key(db, user_id, idempotency_key, _since(now))
    if stored is not None:
        asked, _answered = stored
        if not _same_request(request, asked.content, asked.conversation_id):
            db.rollback()
            log_event(logger, "coach.rejected", logging.WARNING, reason="key_reused")
            raise IdempotencyKeyReused
        reply = _stored_reply(db, user_id, *stored)
        db.commit()
        log_event(logger, "coach.replayed", stored=True)
        return Sent(reply, replayed=True)
    if repo.key_used(db, user_id, idempotency_key):  # past retention: not replayed, not reused
        db.rollback()
        log_event(logger, "coach.rejected", logging.WARNING, reason="key_reused")
        raise IdempotencyKeyReused
    cached = replays.get(user_id, idempotency_key)
    if cached is not None:
        db.rollback()
        (message, conversation_id), reply = cached
        if (message, conversation_id) != (request.message, request.conversation_id):
            log_event(logger, "coach.rejected", logging.WARNING, reason="key_reused")
            raise IdempotencyKeyReused
        log_event(logger, "coach.replayed", stored=False)
        return Sent(reply, replayed=True)

    try:
        profile = _own_profile(db, user)
        consent = consent_active(profile)
        conversation = None
        if request.conversation_id is not None:
            if not consent:
                raise ChatConsentRequired
            conversation = repo.get_conversation(db, user_id, request.conversation_id)
            if conversation is None:
                log_event(
                    logger,
                    "coach.not_found",
                    logging.WARNING,
                    conversation_id=str(request.conversation_id),
                )
                raise ConversationNotFound
        retry = limiter.take(user_id, max_per_day)
        if retry is not None:
            log_event(logger, "coach.rejected", logging.WARNING, reason="daily_limit")
            raise CoachLimitReached(retry)
        ctx = load_context(db, user_id, profile, conversation, now)
        # a plain id: the row may be deleted by the member while the model is answering
        conversation_id = conversation.id if conversation is not None else None
    finally:
        db.rollback()  # nothing written; no transaction or connection held past here

    # The model call, with no transaction open. S5 opens and commits its own for a proposal.
    try:
        # unlinked: `llm.call` records exist only when the model was asked, which would tell the
        # exchanges the router answered itself apart (ADR-0014 §8)
        with unlinked():
            draft = answer_message(
                ctx,
                request.message,
                client,
                catalogue or load_catalog(),
                propose=_executor(db, user, idempotency_key, plan_modifications_per_day),
            )
    except (LLMBusy, LLMUnavailable) as e:
        log_event(
            logger,
            "coach.failed",
            logging.WARNING,
            reason="coach_busy" if isinstance(e, LLMBusy) else "ai_unavailable",
            cause=e.reason,
            provider=client.provider_name,
            model=client.model,
        )
        raise

    routed = draft.result == "routed_before_model" or draft.reply.outcome == "routed"
    if routed:
        # answered, never kept: not stored, not remembered, only counted (ADR-0014 §8)
        db.rollback()
        reply = _unstored_reply(request.message, draft.reply, now)
        _log_reply(draft, reply)
        return Sent(reply, replayed=False)

    if _may_store(db, user_id, conversation_id, now):
        try:
            reply = _store(db, user_id, conversation_id, request.message, idempotency_key, draft)
        except IntegrityError:
            db.rollback()
            twin = repo.exchange_by_key(db, user_id, idempotency_key, _since())
            if twin is None:
                raise
            reply = _stored_reply(db, user_id, *twin)
            db.commit()
            return Sent(reply, replayed=True)
    else:
        db.rollback()
        reply = _unstored_reply(request.message, draft.reply, now)
        replays.put(user_id, idempotency_key, (request.message, request.conversation_id), reply)
    _log_reply(draft, reply)
    return Sent(reply, replayed=False)


def _may_store(
    db: Session, user_id: uuid.UUID, conversation_id: uuid.UUID | None, started: datetime
) -> bool:
    """Checked under a FOR SHARE lock on the profile row, held until the save commits: consent
    still given, no delete-all since the request started, and the conversation (if continued)
    not deleted meanwhile. Otherwise the reply is shown but not saved (ADR-0014 §5)."""
    profile = repo.profile_for_share(db, user_id)
    if not consent_active(profile):
        return False
    assert profile is not None
    cleared = profile.chat_history_cleared_at
    if cleared is not None and cleared >= started:
        return False
    return (
        conversation_id is None or repo.get_conversation(db, user_id, conversation_id) is not None
    )


def _store(
    db: Session,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    content: str,
    key: str,
    draft: CoachDraft,
) -> CoachReply:
    # the profile row is locked FOR SHARE by _may_store in this transaction
    profile = profiles.get(db, user_id)
    assert profile is not None and profile.chat_storage_consent_version is not None
    live = None if conversation_id is None else repo.get_conversation(db, user_id, conversation_id)
    if live is None:
        live = repo.add_conversation(db, user_id, profile.chat_storage_consent_version)
    else:
        repo.touch(db, live)
    a = draft.reply
    asked, answered = repo.add_exchange(
        db,
        user_id=user_id,
        conversation_id=live.id,
        key=key,
        member_content=content,
        reply={
            "content": a.content,
            "outcome": CoachOutcome(a.outcome),
            "proposal_plan_id": a.proposal.plan_id if a.proposal else None,
            "proposal_error": (
                a.proposal_error.model_dump(mode="json") if a.proposal_error else None
            ),
            "cited_cues": [c.model_dump(mode="json") for c in a.cited_cues],
            "reply_metadata": draft.metadata(),
        },
    )
    reply = _stored_reply(db, user_id, asked, answered)
    db.commit()
    return reply


def _unstored_reply(content: str, a: AssistantReply, now: datetime) -> CoachReply:
    return CoachReply(
        conversation_id=None,
        stored=False,
        member_message=CoachMessage(
            id=None,
            role="member",
            content=content,
            created_at=now,
            outcome=None,
            cited_cues=[],
            proposal=None,
            proposal_error=None,
        ),
        assistant_message=CoachMessage(
            id=None,
            role="assistant",
            content=a.content,
            created_at=_now(),
            outcome=a.outcome,
            cited_cues=list(a.cited_cues),
            proposal=a.proposal,
            proposal_error=a.proposal_error,
        ),
    )


def to_message(
    row: CoachMessageRecord, proposals: Mapping[uuid.UUID, tuple[int, str]]
) -> CoachMessage:
    """A stored message as the API returns it. A proposal shows its status now (the member may
    have accepted or declined it since); if its plan row is gone it is no longer shown."""
    proposal = None
    outcome = row.outcome.value if row.outcome is not None else None
    if row.proposal_plan_id is not None and row.proposal_plan_id in proposals:
        version, status = proposals[row.proposal_plan_id]
        proposal = CoachProposal.model_validate(
            {"plan_id": row.proposal_plan_id, "version": version, "status": status}
        )
    elif outcome == "proposal":
        outcome = "answer"  # defensive: the plan version was deleted
    return CoachMessage(
        id=row.id,
        role=row.role.value,
        content=row.content,
        created_at=row.created_at,
        outcome=outcome,
        cited_cues=[CitedCue.model_validate(c) for c in row.cited_cues],
        proposal=proposal,
        proposal_error=(
            CoachProposalError.model_validate(row.proposal_error) if row.proposal_error else None
        ),
    )


def _stored_reply(
    db: Session, user_id: uuid.UUID, asked: CoachMessageRecord, answered: CoachMessageRecord
) -> CoachReply:
    ids = [answered.proposal_plan_id] if answered.proposal_plan_id else []
    states = repo.proposal_states(db, user_id, ids)
    return CoachReply(
        conversation_id=asked.conversation_id,
        stored=True,
        member_message=to_message(asked, states),
        assistant_message=to_message(answered, states),
    )


def _log_reply(draft: CoachDraft, reply: CoachReply) -> None:
    """ADR-0014 §8: the same linked record for every reply; the detail is unlinked or counted."""
    log_event(logger, "coach.replied")
    if reply.assistant_message.outcome == "routed":
        privacy_counters.increment("coach.not_answered")
        return
    meta = draft.metadata()
    fields = {
        "outcome": reply.assistant_message.outcome,
        "result": draft.result,
        "intent": draft.reply.intent,
        "stored": reply.stored,
        "attempts": meta["attempts"],
        "first_issue_codes": meta["first_issue_codes"],
        "prompt_version": draft.prompt_version,
        "provider": draft.provider,
        "model": draft.model,
        "tokens_in": meta["tokens_in"],
        "tokens_out": meta["tokens_out"],
        "latency_ms": meta["latency_ms"],
        "cost_usd": meta["cost_usd"],
        "proposed": reply.assistant_message.proposal is not None,
    }
    with unlinked():
        if draft.result == "escalated":
            log_event(
                logger,
                "coach.escalated",
                logging.WARNING,
                issue_codes=meta["issue_codes"],
                **fields,
            )
        else:
            log_event(logger, "coach.reply_stats", **fields)


# --- conversations ------------------------------------------------------------------------------


def list_conversations(db: Session, user: User) -> list[CoachConversationSummary]:
    rows = repo.list_conversations(db, user.id, _since(), MAX_CONVERSATIONS)
    return [
        CoachConversationSummary(
            id=c.id,
            created_at=c.created_at,
            updated_at=last_at,
            preview=first[:PREVIEW_LENGTH],
            message_count=n,
        )
        for c, n, last_at, first in rows
    ]


def _owned(db: Session, user: User, conversation_id: uuid.UUID) -> CoachConversationRecord:
    conversation = repo.get_conversation(db, user.id, conversation_id)
    if conversation is None:
        log_event(logger, "coach.not_found", logging.WARNING, conversation_id=str(conversation_id))
        raise ConversationNotFound
    return conversation


def get_conversation(db: Session, user: User, conversation_id: uuid.UUID) -> CoachConversation:
    conversation = _owned(db, user, conversation_id)
    rows = repo.messages(db, user.id, conversation.id, _since(), MESSAGES_PER_CONVERSATION)
    if not rows:  # everything in it is past retention
        raise ConversationNotFound
    ids = [m.proposal_plan_id for m in rows if m.proposal_plan_id is not None]
    states = repo.proposal_states(db, user.id, ids)
    return CoachConversation(
        id=conversation.id,
        created_at=conversation.created_at,
        updated_at=max(m.created_at for m in rows),
        messages=[to_message(m, states) for m in rows],
    )


def delete_conversation(db: Session, user: User, conversation_id: uuid.UUID) -> None:
    conversation = _owned(db, user, conversation_id)
    repo.delete_conversation(db, conversation)
    db.commit()
    log_event(logger, "coach.conversation_deleted", conversation_id=str(conversation_id))


def delete_all_conversations(db: Session, user: User) -> int:
    """Delete every saved chat and record when, so an answer in flight is not saved afterwards."""
    profile = repo.profile_for_update(db, user.id)
    if profile is not None:
        profiles.update(db, profile, {"chat_history_cleared_at": _now()})
    count = repo.delete_all_conversations(db, user.id)
    db.commit()
    log_event(logger, "coach.conversations_deleted", count=count)
    return count


__all__ = [
    "RETENTION",
    "ChatConsentRequired",
    "CoachLimitReached",
    "CoachRole",
    "ConversationNotFound",
    "IdempotencyKeyReused",
    "ProfileRequired",
    "Sent",
    "consent_status",
    "delete_all_conversations",
    "delete_conversation",
    "get_conversation",
    "grant_consent",
    "list_conversations",
    "send_message",
    "withdraw_consent",
]
