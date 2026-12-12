import { z } from "zod";
import { MAX_PLAN_ISSUES, PlanStatus, PlanValidationIssue } from "./training-plan";

/**
 * The coaching assistant (FR-09, ADR-0014).
 *
 * - `CoachMessageRequest`: what the member sends (`POST /coach/messages`, with an Idempotency-Key).
 * - `CoachReply`: the member's message and the assistant's reply, as shown. `stored` says whether
 *   they were saved: only with chat-storage consent, and never for an exchange the safety router
 *   answered.
 * - `CoachMessage.outcome` says what the backend did. A plan change is only ever a `proposal`
 *   (a pending version the member accepts or declines on the plan page); `proposal_not_made` says
 *   the backend refused it and why. The assistant's text never claims more than that.
 * - `cited_cues` are built by the API from recorded `feedback_shown` events, never by the model;
 *   the web shows their approved text from `@fitpilot/exercise-rules` (principle 1).
 */

export const COACH_LIMITS = {
  messageLength: 1000,
  contentLength: 2400,
  previewLength: 80,
  citedCues: 10,
  messagesPerConversation: 200,
} as const;

/** Bump when the chat-storage consent copy changes in a way that needs a fresh agreement. */
export const CHAT_CONSENT_VERSION = 1;

const Id = z.string().uuid();
const Timestamp = z.string().datetime({ offset: true });
const SLUG = /^[a-z0-9_]+$/;
const RuleId = z
  .string()
  .regex(/^[a-z0-9_]+(\.[a-z0-9_]+)+$/)
  .max(64);
const MAX_MEASUREMENTS = 16;
const Measurements = z
  .record(z.string().regex(SLUG).max(48), z.number())
  .refine((m) => Object.keys(m).length <= MAX_MEASUREMENTS, {
    message: `at most ${MAX_MEASUREMENTS} measurements`,
  });

/** PUT /coach/consent: the member agreed to the copy shown as `version`. */
export const ChatConsentGrant = z.strictObject({
  version: z.number().int().min(1).max(CHAT_CONSENT_VERSION),
});

/** GET /coach/consent */
export const ChatConsentStatus = z.strictObject({
  /** when the member agreed; null = never, or withdrawn */
  consented_at: Timestamp.nullable(),
  version: z.number().int().positive().nullable(),
  /** the version the UI should ask for */
  current_version: z.number().int().positive(),
  /** true when messages are being saved: agreed, not withdrawn, version still accepted */
  active: z.boolean(),
});

/** POST /coach/messages */
export const CoachMessageRequest = z.strictObject({
  message: z.string().trim().min(1).max(COACH_LIMITS.messageLength),
  /** continue a saved conversation (needs consent); null starts a new one */
  conversation_id: Id.nullable().default(null),
});

export const COACH_OUTCOMES = [
  /** a grounded answer */
  "answer",
  /** a plan change was saved as a pending proposal; the plan itself is unchanged */
  "proposal",
  /** the assistant tried to propose a change and the backend refused; nothing changed */
  "proposal_not_made",
  /** a health or safety topic: referred to appropriate help, no training advice */
  "routed",
  /** outside what the assistant does */
  "unsupported",
  /** no reliable answer after one repair; nothing changed */
  "fallback",
] as const;
export const CoachOutcome = z.enum(COACH_OUTCOMES);

export const COACH_PROPOSAL_ERROR_CODES = [
  "plan_change_invalid",
  "proposal_pending",
  "modification_limit_reached",
  "no_active_plan",
  /** refused for any other reason (e.g. the idempotency key was used for another change) */
  "proposal_failed",
] as const;
export const CoachProposalErrorCode = z.enum(COACH_PROPOSAL_ERROR_CODES);

/** A cue the reply refers to, from the member's recorded sessions. */
export const CitedCue = z.strictObject({
  rule_id: RuleId,
  message_id: z.string().regex(SLUG).max(64),
  exercise_id: z.string().regex(SLUG).max(64),
  /** the most recent session it was shown in */
  session_id: Id,
  /** how often it was shown in the sessions the assistant could see */
  times_shown: z.number().int().positive(),
  /** the measurements behind its most recent showing */
  last_measurements: Measurements,
});

/** The pending version an assistant proposal created; `status` is its status now. */
export const CoachProposal = z.strictObject({
  plan_id: Id,
  version: z.number().int().positive(),
  status: PlanStatus,
});

export const CoachProposalError = z.strictObject({
  code: CoachProposalErrorCode,
  /** the validator's issues for `plan_change_invalid`; empty otherwise */
  issues: z.array(PlanValidationIssue).max(MAX_PLAN_ISSUES),
});

export const CoachMessage = z
  .strictObject({
    /** null when the message was not saved */
    id: Id.nullable(),
    role: z.enum(["member", "assistant"]),
    content: z.string().min(1).max(COACH_LIMITS.contentLength),
    created_at: Timestamp,
    /** what the backend did; null exactly on member messages */
    outcome: CoachOutcome.nullable(),
    cited_cues: z.array(CitedCue).max(COACH_LIMITS.citedCues),
    proposal: CoachProposal.nullable(),
    proposal_error: CoachProposalError.nullable(),
  })
  .superRefine((m, ctx) => {
    const issue = (message: string, path: string) =>
      ctx.addIssue({ code: "custom", message, path: [path] });
    if ((m.role === "member") !== (m.outcome === null)) {
      issue("outcome is null exactly on member messages", "outcome");
    }
    if (m.role === "member" && m.cited_cues.length > 0) {
      issue("member messages cite no cues", "cited_cues");
    }
    if ((m.outcome === "proposal") !== (m.proposal !== null)) {
      issue("proposal is set exactly when the outcome is proposal", "proposal");
    }
    if ((m.outcome === "proposal_not_made") !== (m.proposal_error !== null)) {
      issue(
        "proposal_error is set exactly when the outcome is proposal_not_made",
        "proposal_error",
      );
    }
  });

/** POST /coach/messages response */
export const CoachReply = z
  .strictObject({
    /** the saved conversation; null when nothing was stored */
    conversation_id: Id.nullable(),
    stored: z.boolean(),
    member_message: CoachMessage,
    assistant_message: CoachMessage,
  })
  .superRefine((r, ctx) => {
    const ids = [r.conversation_id, r.member_message.id, r.assistant_message.id];
    if (r.stored ? ids.some((id) => id === null) : ids.some((id) => id !== null)) {
      ctx.addIssue({
        code: "custom",
        message: "a stored reply has a conversation and message ids; an unstored one has none",
        path: ["stored"],
      });
    }
    if (r.member_message.role !== "member" || r.assistant_message.role !== "assistant") {
      ctx.addIssue({ code: "custom", message: "roles out of order", path: ["member_message"] });
    }
  });

/** GET /coach/conversations item */
export const CoachConversationSummary = z.strictObject({
  id: Id,
  created_at: Timestamp,
  updated_at: Timestamp,
  /** the start of the first message still kept */
  preview: z.string().max(COACH_LIMITS.previewLength),
  message_count: z.number().int().nonnegative(),
});

/** GET /coach/conversations/{id} */
export const CoachConversation = z
  .strictObject({
    id: Id,
    created_at: Timestamp,
    updated_at: Timestamp,
    messages: z.array(CoachMessage).max(COACH_LIMITS.messagesPerConversation),
  })
  .superRefine((c, ctx) => {
    if (c.messages.some((m) => m.id === null)) {
      ctx.addIssue({ code: "custom", message: "stored messages have ids", path: ["messages"] });
    }
  });

export type ChatConsentGrant = z.infer<typeof ChatConsentGrant>;
export type ChatConsentStatus = z.infer<typeof ChatConsentStatus>;
export type CoachMessageRequest = z.input<typeof CoachMessageRequest>;
export type CoachOutcome = z.infer<typeof CoachOutcome>;
export type CoachProposalErrorCode = z.infer<typeof CoachProposalErrorCode>;
export type CitedCue = z.infer<typeof CitedCue>;
export type CoachProposal = z.infer<typeof CoachProposal>;
export type CoachProposalError = z.infer<typeof CoachProposalError>;
export type CoachMessage = z.infer<typeof CoachMessage>;
export type CoachReply = z.infer<typeof CoachReply>;
export type CoachConversationSummary = z.infer<typeof CoachConversationSummary>;
export type CoachConversation = z.infer<typeof CoachConversation>;
