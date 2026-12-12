"""The coaching assistant's API shapes (FR-09, ADR-0014). Mirror of
packages/exercise-contracts/src/coach.ts; tests/test_coach_contract_parity.py fails when they drift.

The model's own output (`CoachTurn`) is not here: it never leaves the API, so it lives with the
service (app/services/coaching/turn.py).
"""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.plan import MAX_PLAN_ISSUES, PlanStatus, PlanValidationIssue
from app.schemas.session import ExerciseId, Measurements, MessageId, RuleId

# COACH_LIMITS in coach.ts
MESSAGE_LENGTH = 1000
CONTENT_LENGTH = 2400
PREVIEW_LENGTH = 80
CITED_CUES = 10
MESSAGES_PER_CONVERSATION = 200

# Bump when the consent copy changes in a way that needs a fresh agreement; raise the minimum too
# so older agreements stop counting (as TRACKING_CONSENT_VERSION).
CHAT_CONSENT_VERSION = 1
MIN_CHAT_CONSENT_VERSION = 1

CoachOutcome = Literal[
    "answer", "proposal", "proposal_not_made", "routed", "unsupported", "fallback"
]
COACH_OUTCOMES: tuple[CoachOutcome, ...] = (
    "answer",
    "proposal",
    "proposal_not_made",
    "routed",
    "unsupported",
    "fallback",
)
CoachProposalErrorCode = Literal[
    "plan_change_invalid",
    "proposal_pending",
    "modification_limit_reached",
    "no_active_plan",
    "proposal_failed",
]
Role = Literal["member", "assistant"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChatConsentGrant(_Strict):
    version: int = Field(ge=MIN_CHAT_CONSENT_VERSION, le=CHAT_CONSENT_VERSION)


class ChatConsentStatus(_Strict):
    consented_at: AwareDatetime | None
    version: int | None = Field(gt=0)
    current_version: int = Field(gt=0)
    active: bool


class CoachMessageRequest(_Strict):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MESSAGE_LENGTH)
    ]
    conversation_id: UUID | None = None


class CitedCue(_Strict):
    rule_id: RuleId
    message_id: MessageId
    exercise_id: ExerciseId
    session_id: UUID
    times_shown: int = Field(gt=0)
    last_measurements: Measurements


class CoachProposal(_Strict):
    plan_id: UUID
    version: int = Field(gt=0)
    status: PlanStatus


class CoachProposalError(_Strict):
    code: CoachProposalErrorCode
    issues: list[PlanValidationIssue] = Field(max_length=MAX_PLAN_ISSUES)


class CoachMessage(_Strict):
    id: UUID | None
    role: Role
    content: str = Field(min_length=1, max_length=CONTENT_LENGTH)
    created_at: AwareDatetime
    outcome: CoachOutcome | None
    cited_cues: list[CitedCue] = Field(max_length=CITED_CUES)
    proposal: CoachProposal | None
    proposal_error: CoachProposalError | None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.role == "member") != (self.outcome is None):
            raise ValueError("outcome is null exactly on member messages")
        if self.role == "member" and self.cited_cues:
            raise ValueError("member messages cite no cues")
        if (self.outcome == "proposal") != (self.proposal is not None):
            raise ValueError("proposal is set exactly when the outcome is proposal")
        if (self.outcome == "proposal_not_made") != (self.proposal_error is not None):
            raise ValueError("proposal_error is set exactly when the outcome is proposal_not_made")
        return self


class CoachReply(_Strict):
    conversation_id: UUID | None
    stored: bool
    member_message: CoachMessage
    assistant_message: CoachMessage

    @model_validator(mode="after")
    def _shape(self) -> Self:
        ids = (self.conversation_id, self.member_message.id, self.assistant_message.id)
        if any(i is None for i in ids) if self.stored else any(i is not None for i in ids):
            raise ValueError(
                "a stored reply has a conversation and message ids; an unstored one has none"
            )
        if self.member_message.role != "member" or self.assistant_message.role != "assistant":
            raise ValueError("roles out of order")
        return self


class CoachConversationSummary(_Strict):
    id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime
    preview: str = Field(max_length=PREVIEW_LENGTH)
    message_count: int = Field(ge=0)


class CoachConversation(_Strict):
    id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime
    messages: list[CoachMessage] = Field(max_length=MESSAGES_PER_CONVERSATION)

    @model_validator(mode="after")
    def _stored(self) -> Self:
        if any(m.id is None for m in self.messages):
            raise ValueError("stored messages have ids")
        return self
