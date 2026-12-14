import type { MemberEscalationView } from "@fitpilot/exercise-contracts";

/** What the join form shows after the server action ran. */
export type JoinState =
  | { status: "idle" }
  | { status: "joined"; gymName: string }
  | { status: "error"; code: string };

/** What "Ask my trainer" shows after the server action ran. */
export type AskState =
  | { status: "idle" }
  | { status: "sent"; escalation: MemberEscalationView; existing: boolean }
  | { status: "error"; code: string };

export type ActionResult = { ok: true } | { ok: false; code: string };

export const JOIN_IDLE: JoinState = { status: "idle" };
export const ASK_IDLE: AskState = { status: "idle" };

export const JOIN_ERRORS: Record<string, string> = {
  consent_required: "Tick the box to agree to what your gym's trainers can see, or don't join.",
  invalid: "Check the code (10 letters and numbers) and your name (1 to 40 characters).",
  gym_not_found: "No gym has that code. Check it with your gym.",
  already_in_a_gym: "You already belong to a gym. Leave it before joining another.",
  unknown: "Something went wrong and you didn't join. Please try again.",
};

export const ASK_ERRORS: Record<string, string> = {
  no_trainer: "You don't have a trainer to ask yet. Your gym assigns one.",
  invalid: "Choose a reason. A note can be up to 280 characters.",
  unknown: "Something went wrong and your request wasn't sent. Please try again.",
};

export const LEAVE_ERROR = "We couldn't take you out of the gym. Please try again.";

export const message = (messages: Record<string, string>, code: string) =>
  messages[code] ?? messages.unknown!;
