import type { PlanValidationIssue } from "@fitpilot/exercise-contracts";

export type ChangeErrorCode =
  | "invalid"
  | "bad_input"
  | "proposal_pending"
  | "proposal_not_pending"
  | "plan_not_found"
  | "modification_limit_reached"
  | "profile_required"
  | "idempotency_key_reused"
  | "unknown";

/** Why a change or a decision was refused. `issues` are the validator's, for `invalid`. */
export interface ChangeFailure {
  code: ChangeErrorCode;
  issues: PlanValidationIssue[];
  retryAfterS: number | null;
}

/** What "Change this exercise" shows after the server action ran. */
export type ChangeState =
  | { status: "idle" }
  | { status: "proposed"; planId: string; version: number; replayed: boolean }
  | ({ status: "error" } & ChangeFailure);

/** What the accept / decline buttons show. */
export type DecisionState =
  | { status: "idle" }
  | { status: "confirmed"; version: number }
  | { status: "declined"; version: number }
  | ({ status: "error" } & ChangeFailure);

export const CHANGE_IDLE: ChangeState = { status: "idle" };
export const DECISION_IDLE: DecisionState = { status: "idle" };
