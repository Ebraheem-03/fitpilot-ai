import type {
  PlanChangeRecord,
  PlanIssueCode,
  PlannedExercise,
  PlanSource,
  PlanStatus,
} from "@fitpilot/exercise-contracts";
import type { ChangeErrorCode } from "./change-state";
import type { GenerateErrorCode } from "./generate-state";

export const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "3 × 10 reps" or "3 × 30 s", from the plan's reps-or-duration pair. */
export function prescriptionLabel(
  exercise: Pick<PlannedExercise, "sets" | "reps" | "duration_s">,
): string {
  return exercise.reps !== null
    ? `${exercise.sets} × ${exercise.reps} reps`
    : `${exercise.sets} × ${exercise.duration_s} s`;
}

export const restLabel = (restS: number) => `Rest ${restS} s between sets`;

export const STATUS_LABELS: Record<PlanStatus, string> = {
  active: "Current",
  needs_review: "Waiting for a trainer",
  superseded: "Earlier version",
  proposed: "Waiting for your decision",
  declined: "Declined",
  expired: "Out of date",
};

/** Who made a version (FR-02, FR-10). */
export const SOURCE_LABELS: Record<PlanSource, string> = {
  generated: "Generated from your profile",
  member_modification: "Changed by you",
  adjustment_rule: "Suggested from your workout history",
  assistant: "Suggested by the coach assistant",
  trainer: "Changed by your trainer",
};

/** Plain-words reason per validator code. The validator's own message is shown as detail. */
export const ISSUE_EXPLANATIONS: Record<PlanIssueCode, string> = {
  generation_failed: "The coach could not put a plan together this time.",
  schema: "The draft was not in the format a plan needs.",
  reps_or_duration: "An exercise was missing how many reps or how long to hold it.",
  days_distinct: "The same weekday was used twice.",
  duplicate_exercise: "An exercise appeared twice on the same day.",
  catalogue: "The draft included an exercise that is not in our approved exercise library.",
  equipment: "The draft used equipment you did not say you have.",
  days_count: "The number of training days did not match what you asked for.",
  prescription: "An exercise was set up in reps when it is a timed hold, or the other way round.",
  session_length: "A day's workout would run longer than the time you have.",
  medical_claim: "The draft used medical wording that a trainer needs to check.",
  edit_target: "That exercise is not in your plan on that day.",
  no_change: "The change would leave the exercise exactly as it is.",
};

/** The same codes as they apply to a change you asked for (not a generated draft). */
export const CHANGE_ISSUE_EXPLANATIONS: Record<PlanIssueCode, string> = {
  ...ISSUE_EXPLANATIONS,
  catalogue: "That exercise is not in our approved exercise library.",
  equipment: "That exercise needs equipment you did not say you have.",
  days_count: "The change would alter how many days you train.",
  prescription: "That exercise is counted in the other way: reps for some, seconds for others.",
  session_length: "The workout would run longer than the time you have for a session.",
  medical_claim: "Please describe training only, without medical wording.",
  duplicate_exercise: "That exercise is already in the plan on that day.",
};

export const NEEDS_REVIEW_HEADLINE = "A trainer needs to check this plan before you can use it";

/** "3 × 10 reps" for one exercise, with the rest: what a change shows on each side. */
export const plannedLabel = (e: PlannedExercise) => `${prescriptionLabel(e)}, rest ${e.rest_s} s`;

/** One line for what a change did: "Bodyweight Squat → Reverse Lunge" or "3 × 10 reps → 4 × 10 reps". */
export function describeChange(change: PlanChangeRecord, nameOf: (id: string) => string): string {
  const { before, after } = change;
  if (change.kind === "swap") {
    return `${nameOf(before.exercise_id)} → ${nameOf(after.exercise_id)} (${plannedLabel(after)})`;
  }
  const parts: string[] = [];
  if (prescriptionLabel(before) !== prescriptionLabel(after)) {
    parts.push(`${prescriptionLabel(before)} → ${prescriptionLabel(after)}`);
  }
  if (before.rest_s !== after.rest_s) parts.push(`rest ${before.rest_s} s → ${after.rest_s} s`);
  return `${nameOf(before.exercise_id)}: ${parts.join(", ")}`;
}

export interface GenerateMessage {
  title: string;
  /** a link the message offers, when there is one */
  link?: { href: string; label: string };
}

/** What to tell the member when generation fails. Never offers a made-up plan. */
export function errorMessage(code: GenerateErrorCode, retryAfterS: number | null): GenerateMessage {
  switch (code) {
    case "coach_busy":
      return {
        title:
          retryAfterS === null
            ? "The coach is busy, try again in a little while."
            : `The coach is busy, try again in ${retryAfterS} s.`,
      };
    case "ai_unavailable":
      return {
        title:
          "Plan generation isn't available right now. Your current plan, if you have one, is unchanged. Please try again later.",
      };
    case "profile_required":
      return {
        title: "Set up your training profile first so the plan fits you.",
        link: { href: "/app/onboarding", label: "Set up your profile" },
      };
    case "generation_in_progress":
      return {
        title:
          retryAfterS === null
            ? "A plan is already being generated. Try again in a moment."
            : `A plan is already being generated. Try again in ${retryAfterS} s.`,
      };
    case "unknown":
      return { title: "Something went wrong and no plan was created. Please try again." };
  }
}

export interface ChangeMessage {
  title: string;
  link?: { href: string; label: string };
}

/** What to tell the member when a change or a decision is refused. Nothing is ever changed quietly. */
export function changeErrorMessage(
  code: ChangeErrorCode,
  retryAfterS: number | null,
): ChangeMessage {
  switch (code) {
    case "invalid":
      return { title: "That change breaks a rule of your plan, so nothing was saved:" };
    case "bad_input":
      return {
        title: "Check the numbers: sets 1 to 6, reps 1 to 30, seconds 10 to 180, rest 15 to 240.",
      };
    case "proposal_pending":
      return { title: "Decide on the change waiting for you first, then try again." };
    case "proposal_not_pending":
      return {
        title: "That change is not waiting for a decision any more. Your plan was not changed.",
      };
    case "plan_not_found":
      return { title: "You don't have a current plan to change. Generate one first." };
    case "modification_limit_reached":
      return {
        title:
          retryAfterS === null
            ? "You have reached today's limit for plan changes. Try again later."
            : `You have reached today's limit for plan changes. Try again in ${Math.ceil(retryAfterS / 60)} min.`,
      };
    case "profile_required":
      return {
        title: "Set up your training profile first so changes can be checked against it.",
        link: { href: "/app/onboarding", label: "Set up your profile" },
      };
    case "idempotency_key_reused":
    case "unknown":
      return { title: "Something went wrong and your plan was not changed. Please try again." };
  }
}
