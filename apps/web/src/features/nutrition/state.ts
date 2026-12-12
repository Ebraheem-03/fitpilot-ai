import type { ReferralReason } from "@fitpilot/exercise-contracts";

export type MealGenerateErrorCode =
  | "nutrition_preferences_required"
  | "generation_in_progress"
  | "meal_plan_limit_reached"
  | "coach_busy"
  | "ai_unavailable"
  | "unknown";

/** What the generate form shows after the server action ran. */
export type MealGenerateState =
  | { status: "idle" }
  | {
      status: "plan";
      planStatus: "active" | "needs_review";
      planId: string;
      version: number;
      replayed: boolean;
    }
  | { status: "referral"; reasons: ReferralReason[]; message: string }
  | { status: "error"; code: MealGenerateErrorCode; retryAfterS: number | null };

export const IDLE: MealGenerateState = { status: "idle" };

export type PreferencesState = { status: "idle" | "saved" } | { status: "error"; message: string };

export const PREFERENCES_IDLE: PreferencesState = { status: "idle" };
