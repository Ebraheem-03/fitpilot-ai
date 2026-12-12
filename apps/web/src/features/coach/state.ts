import type { CoachReply } from "@fitpilot/exercise-contracts";

export type CoachErrorCode =
  | "profile_required"
  | "chat_consent_required"
  | "conversation_not_found"
  | "idempotency_key_reused"
  | "coach_limit_reached"
  | "coach_busy"
  | "ai_unavailable"
  | "unknown";

/** What one send returned. The reply is the API's, never assumed. */
export type SendResult =
  | { status: "reply"; reply: CoachReply; replayed: boolean }
  | { status: "error"; code: CoachErrorCode; retryAfterS: number | null };

export type ActionResult = { ok: true } | { ok: false };
