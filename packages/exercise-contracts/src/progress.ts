import { z } from "zod";
import { DayOfWeek, PlannedExercise } from "./training-plan";

/**
 * Progress and rule-based adjustments (FR-10, M4 S6). Everything here describes RECORDED activity:
 * sessions, sets, reps, seconds, cue counts and the difficulty the member reported. Nothing states
 * or implies a change in strength, fitness or the body: a few recorded sessions cannot show that
 * (FR-10: "avoid claiming that short-term changes establish meaningful physiological
 * improvement"). Pydantic mirror: `services/api/app/schemas/progress.py` (parity-tested).
 */

export const PROGRESS_LIMITS = {
  weeks: { min: 1, max: 26, default: 8 },
  /** most recent points kept per exercise */
  pointsPerExercise: 60,
  exercises: 50,
  suggestions: 8,
  /** a rule needs this many of the latest sessions of the same plan day */
  sessionsCited: 2,
} as const;

const ExerciseId = z
  .string()
  .regex(/^[a-z0-9_]+$/)
  .max(64);
const RuleId = z
  .string()
  .regex(/^[a-z0-9_]+(\.[a-z0-9_]+)+$/)
  .max(64);
const Difficulty = z.number().int().min(1).max(10);
const Count = z.number().int().min(0);
const Timestamp = z.string().datetime({ offset: true });

/** One recorded exercise in one completed session. */
export const ProgressPoint = z.strictObject({
  session_id: z.string().uuid(),
  completed_at: Timestamp,
  skipped: z.boolean(),
  /** at least one set was counted by the camera */
  tracked: z.boolean(),
  set_count: Count,
  total_reps: Count,
  total_duration_s: Count,
  cue_count: Count,
  /** what the member reported for the exercise (their last rated set); null when not rated */
  perceived_difficulty: Difficulty.nullable(),
});

export const ExerciseProgress = z.strictObject({
  exercise_id: ExerciseId,
  sessions_done: Count,
  sessions_skipped: Count,
  total_sets: Count,
  total_reps: Count,
  total_duration_s: Count,
  cue_count: Count,
  /** {rule_id: times shown}: cues the member was shown, each from a versioned rule (FR-06) */
  cue_counts: z.record(RuleId, Count),
  /** oldest first; the latest PROGRESS_LIMITS.pointsPerExercise */
  points: z.array(ProgressPoint).max(PROGRESS_LIMITS.pointsPerExercise),
});

/** Sessions completed in one week (Monday to Sunday, UTC). */
export const ProgressWeek = z.strictObject({
  week_start: z.string().date(),
  sessions_completed: Count,
});

export const ProgressSummary = z.strictObject({
  weeks: z.number().int().min(PROGRESS_LIMITS.weeks.min).max(PROGRESS_LIMITS.weeks.max),
  since: Timestamp,
  until: Timestamp,
  consistency: z.strictObject({
    sessions_completed: Count,
    /** distinct days (UTC) with a completed session */
    active_days: Count,
    /** days in the member's current plan; null when they have none */
    target_days_per_week: Count.nullable(),
    /** weeks (of those listed) with at least that many completed sessions; null without a plan */
    weeks_at_target: Count.nullable(),
    /** oldest first, one entry per week in the window, empty weeks included */
    weeks_detail: z.array(ProgressWeek).max(PROGRESS_LIMITS.weeks.max),
  }),
  completion: z.strictObject({
    sessions_started: Count,
    sessions_completed: Count,
    exercises_recorded: Count,
    exercises_skipped: Count,
  }),
  /** exercises with at least one recorded or skipped entry, most recent first */
  exercises: z.array(ExerciseProgress).max(PROGRESS_LIMITS.exercises),
});

// --- Rule-based adjustments -------------------------------------------------------------------

export const ADJUSTMENT_RULES = ["progress.two_full_sessions", "ease.two_hard_sessions"] as const;
export const AdjustmentRuleId = z.enum(ADJUSTMENT_RULES);

/** A session a rule used, as recorded. */
export const CitedSession = z.strictObject({
  session_id: z.string().uuid(),
  completed_at: Timestamp,
  sets_recorded: Count,
  total_reps: Count,
  total_duration_s: Count,
  perceived_difficulty: Difficulty.nullable(),
});

/** Which rule fired for which exercise, and the sessions it was based on (newest first). */
export const AdjustmentCitation = z.strictObject({
  rule_id: AdjustmentRuleId,
  exercise_id: ExerciseId,
  day_of_week: DayOfWeek,
  /** only sessions that still exist; empty when the member deleted them since */
  sessions: z.array(CitedSession).max(PROGRESS_LIMITS.sessionsCited),
});

/** A change the rules would propose now. Nothing is changed until the member accepts it. */
export const AdjustmentSuggestion = z.strictObject({
  ...AdjustmentCitation.shape,
  before: PlannedExercise,
  after: PlannedExercise,
  /** plain statement of the recorded activity and the proposed number */
  summary: z.string().min(1).max(300),
});

/** GET /progress/adjustments */
export const AdjustmentSuggestions = z.strictObject({
  /** the active plan the suggestions are about; null without one */
  plan_id: z.string().uuid().nullable(),
  suggestions: z.array(AdjustmentSuggestion).max(PROGRESS_LIMITS.suggestions),
  /** a rule-based proposal already waiting for the member's decision, with what it cites */
  pending: z
    .strictObject({
      plan_id: z.string().uuid(),
      citations: z.array(AdjustmentCitation).max(PROGRESS_LIMITS.suggestions),
    })
    .nullable(),
  /** true when another proposal (any source) is waiting: a new one can't be made until decided */
  blocked: z.boolean(),
});

export type ProgressPoint = z.infer<typeof ProgressPoint>;
export type ExerciseProgress = z.infer<typeof ExerciseProgress>;
export type ProgressWeek = z.infer<typeof ProgressWeek>;
export type ProgressSummary = z.infer<typeof ProgressSummary>;
export type AdjustmentRuleId = z.infer<typeof AdjustmentRuleId>;
export type CitedSession = z.infer<typeof CitedSession>;
export type AdjustmentCitation = z.infer<typeof AdjustmentCitation>;
export type AdjustmentSuggestion = z.infer<typeof AdjustmentSuggestion>;
export type AdjustmentSuggestions = z.infer<typeof AdjustmentSuggestions>;
