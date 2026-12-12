import type {
  AdjustmentRuleId,
  PlannedExercise,
  CitedSession,
  ProgressPoint,
} from "@fitpilot/exercise-contracts";
import type { ProposeAdjustmentsFailure } from "@/lib/api-progress";

/**
 * Words for the progress view (FR-10). Everything states what was RECORDED: sessions, sets, reps,
 * seconds, cue counts and the difficulty the member reported. Nothing says or implies a change in
 * strength, fitness or the body: a few recorded sessions cannot show that. `labels.test.ts` scans
 * every string here for such claims.
 */

export const PROGRESS_TITLE = "Your progress";
export const PROGRESS_INTRO =
  "What you recorded in your workouts: how often you trained, the sets and reps you logged and the cues you were shown.";
export const RECORDED_ONLY_NOTE =
  "These numbers only describe what you recorded. A few sessions can't show whether your body has changed, so we don't say that.";

export const WEEKS_OPTIONS = [4, 8, 12, 26] as const;

export const NO_SESSIONS = "You haven't recorded a workout in this period yet.";
export const NO_EXERCISES = "No exercise has been recorded in this period yet.";

export const ADJUSTMENTS_TITLE = "Suggested changes to your plan";
export const ADJUSTMENTS_INTRO =
  "Fixed rules look at the sets you recorded for your current plan. They only suggest: your plan stays as it is until you accept a change.";
export const NO_SUGGESTIONS =
  "Nothing to suggest yet. The rules need your last two recorded workouts of the same plan day.";
export const PENDING_NOTE =
  "A suggestion is waiting for your decision. Your plan does not change until you accept it.";
export const BLOCKED_NOTE =
  "A change to your plan is waiting for your decision. Decide on it before a new one can be made.";

/** The rule, in plain words. */
export const RULE_LABELS: Record<AdjustmentRuleId, string> = {
  "progress.two_full_sessions": "Every planned set recorded in two workouts in a row",
  "ease.two_hard_sessions": "Rated 9 or 10 out of 10 in two workouts in a row",
};

export const PROPOSE_ERRORS: Record<ProposeAdjustmentsFailure, string> = {
  no_adjustments: "There is nothing to suggest right now.",
  proposal_pending: "A change is already waiting for your decision. Decide on it first.",
  plan_change_invalid: "That change would break a rule of your plan, so nothing was saved.",
  modification_limit_reached: "You have reached today's limit for plan changes. Try again later.",
  plan_not_found: "You don't have a current plan to adjust.",
  profile_required: "Set up your training profile first.",
};
export const PROPOSE_UNKNOWN = "We couldn't store the suggestion. Please try again.";

const DATE = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** "12 Dec 2026" (UTC, like the weeks in the view). */
export const formatDay = (iso: string) => DATE.format(new Date(iso));

/** "Week of 7 Dec" from a `YYYY-MM-DD` Monday. */
export const weekLabel = (weekStart: string) =>
  `Week of ${new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${weekStart}T00:00:00Z`))}`;

/** What one exercise had in one session: "3 sets · 30 reps", "3 sets · 90 s" or "Skipped". */
export function pointLabel(
  point: Pick<ProgressPoint, "skipped" | "set_count" | "total_reps" | "total_duration_s">,
) {
  if (point.skipped) return "Skipped";
  const sets = `${point.set_count} ${point.set_count === 1 ? "set" : "sets"}`;
  if (point.total_reps > 0) return `${sets} · ${point.total_reps} reps`;
  if (point.total_duration_s > 0) return `${sets} · ${point.total_duration_s} s`;
  return sets;
}

/** The same for a session a suggestion cites, with what the member reported, if anything. */
export function citedLabel(session: CitedSession): string {
  const parts = [
    `${session.sets_recorded} ${session.sets_recorded === 1 ? "set" : "sets"} recorded`,
    session.total_reps > 0 ? `${session.total_reps} reps` : `${session.total_duration_s} s`,
  ];
  if (session.perceived_difficulty !== null) {
    parts.push(`you rated it ${session.perceived_difficulty}/10`);
  }
  return parts.join(", ");
}

export const reportedLabel = (difficulty: number | null) =>
  difficulty === null ? "not rated" : `rated ${difficulty}/10`;

/** "3 × 10 reps" or "3 × 30 s": a planned exercise's sets and its reps or seconds. */
export const prescriptionText = (e: Pick<PlannedExercise, "sets" | "reps" | "duration_s">) =>
  e.reps !== null ? `${e.sets} × ${e.reps} reps` : `${e.sets} × ${e.duration_s} s`;
