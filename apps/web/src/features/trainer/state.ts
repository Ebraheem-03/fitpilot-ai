import type { PlanValidationIssue } from "@fitpilot/exercise-contracts";

/** What the trainer's "Change plan" form shows after the server action ran. */
export type TrainerChangeState =
  | { status: "idle" }
  | { status: "changed"; version: number; replayed: boolean }
  | { status: "error"; code: string; issues: PlanValidationIssue[]; retryAfterS: number | null };

export type QueueResult = { ok: true } | { ok: false; code: string };

export type RaiseState =
  { status: "idle" } | { status: "raised" } | { status: "error"; code: string };

export const CHANGE_IDLE: TrainerChangeState = { status: "idle" };
export const RAISE_IDLE: RaiseState = { status: "idle" };

export const CHANGE_ERRORS: Record<string, string> = {
  bad_input:
    "Check the change: pick an exercise, keep sets 1 to 6, reps 1 to 30, seconds 10 to 180 and rest 15 to 240, and give a reason.",
  invalid: "That change breaks a rule of the member's plan, so nothing was saved:",
  not_found: "This member isn't assigned to you any more.",
  plan_not_found: "The member has no current plan to change.",
  profile_required: "The member has no training profile, so a change can't be checked.",
  modification_limit_reached: "Today's limit for changes to this plan is reached. Try again later.",
  idempotency_key_reused: "Something went wrong and the plan was not changed. Please try again.",
  unknown: "Something went wrong and the plan was not changed. Please try again.",
};

export const QUEUE_ERRORS: Record<string, string> = {
  escalation_resolved: "This escalation is already resolved.",
  not_found: "This escalation isn't in your queue any more.",
  invalid: "Choose how you resolved it. A note can be up to 280 characters.",
  unknown: "Something went wrong. Please try again.",
};

export const message = (messages: Record<string, string>, code: string) =>
  messages[code] ?? messages.unknown!;
