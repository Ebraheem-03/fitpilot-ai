import type { CoachProposalErrorCode, PlanStatus } from "@fitpilot/exercise-contracts";
import type { CoachErrorCode } from "./state";

const wait = (s: number | null) =>
  s === null
    ? ""
    : s < 120
      ? ` Try again in ${s} seconds.`
      : ` Try again in ${Math.ceil(s / 60)} minutes.`;

/** What went wrong when a message could not be answered. Nothing was changed in any case. */
export function sendErrorMessage(code: CoachErrorCode, retryAfterS: number | null): string {
  switch (code) {
    case "profile_required":
      return "Set up your training profile first, then the coach can help.";
    case "chat_consent_required":
      return "Saving chats is off, so this conversation can't be continued. Start a new chat.";
    case "conversation_not_found":
      return "That conversation isn't available any more. Start a new chat.";
    case "idempotency_key_reused":
      return "That message couldn't be sent as it was. Please send it again.";
    case "coach_limit_reached":
      return `You've reached today's limit for messages to the coach.${wait(retryAfterS)}`;
    case "coach_busy":
      return `The coach is busy right now.${wait(retryAfterS)}`;
    case "ai_unavailable":
      return "The coach is unavailable right now. Please try again later.";
    case "unknown":
      return "Something went wrong and your message wasn't answered. Please try again.";
  }
}

/** A proposal's status now: the member may have accepted or declined it since. */
export const PROPOSAL_STATUS_LABELS: Record<PlanStatus, string> = {
  proposed: "waiting for your decision",
  active: "you accepted it; it is your plan now",
  superseded: "you accepted it; a newer version has replaced it since",
  declined: "you declined it",
  expired: "expired: your plan was replaced before you decided",
  needs_review: "under review",
};

export const PROPOSAL_ERROR_TITLES: Record<CoachProposalErrorCode, string> = {
  plan_change_invalid: "Not proposed: the change would break a rule of your plan",
  proposal_pending: "Not proposed: another change is waiting for your decision",
  modification_limit_reached: "Not proposed: today's limit for plan changes is reached",
  no_active_plan: "Not proposed: you don't have an active plan yet",
  proposal_failed: "Not proposed: the change could not be made",
};

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en", { dateStyle: "medium" });
}
