import { z } from "zod";

/**
 * Weekly training plan (FR-02, blueprint §6). `TrainingPlan` is exactly what the LLM is asked to
 * produce (ADR-0006: strict JSON schema, so every field is required and the "absent" spelling is
 * `null`). Shape from the M3 S0 spike (docs/evaluation/llm-spike-2026-10-28.md).
 *
 * The contract checks what a plan must satisfy on its own: bounds, exactly one of reps or
 * duration, distinct days, no exercise twice in a day. What depends on the catalogue and the
 * member (catalogue ids, reps vs duration per exercise, equipment, days per week, session length)
 * is the API's domain validation (`services/api/app/services/plans/validation.py`), which runs
 * before anything is saved or shown.
 */

export const DAYS_OF_WEEK = [
  "monday",
  "tuesday",
  "wednesday",
  "thursday",
  "friday",
  "saturday",
  "sunday",
] as const;
export const DayOfWeek = z.enum(DAYS_OF_WEEK);

/** Bounds the generator must stay inside (shared with the prompt and the API mirror). */
export const PLAN_LIMITS = {
  sets: { min: 1, max: 6 },
  reps: { min: 1, max: 30 },
  duration_s: { min: 10, max: 180 },
  rest_s: { min: 15, max: 240 },
  exercisesPerDay: { min: 1, max: 8 },
  progressionLength: 200,
  focusLength: 80,
  rationaleLength: 600,
} as const;

const ExerciseId = z
  .string()
  .regex(/^[a-z0-9_]+$/)
  .max(64);
const between = (limits: { min: number; max: number }) =>
  z.number().int().min(limits.min).max(limits.max);

export const PlannedExercise = z
  .strictObject({
    /** a catalogue id; the API checks it against `data/exercise-catalog` */
    exercise_id: ExerciseId,
    sets: between(PLAN_LIMITS.sets),
    /** set for rep-based exercises, null for timed ones */
    reps: between(PLAN_LIMITS.reps).nullable(),
    /** set for timed exercises (seconds per set), null for rep-based ones */
    duration_s: between(PLAN_LIMITS.duration_s).nullable(),
    rest_s: between(PLAN_LIMITS.rest_s),
    /** one sentence on how to progress week to week */
    progression: z.string().min(1).max(PLAN_LIMITS.progressionLength),
  })
  .superRefine((exercise, ctx) => {
    if ((exercise.reps === null) === (exercise.duration_s === null)) {
      ctx.addIssue({
        code: "custom",
        message: "a planned exercise needs exactly one of reps or duration_s",
        path: ["reps"],
      });
    }
  });

export const TrainingDay = z
  .strictObject({
    day_of_week: DayOfWeek,
    focus: z.string().min(1).max(PLAN_LIMITS.focusLength),
    exercises: z
      .array(PlannedExercise)
      .min(PLAN_LIMITS.exercisesPerDay.min)
      .max(PLAN_LIMITS.exercisesPerDay.max),
  })
  .superRefine((day, ctx) => {
    const ids = day.exercises.map((e) => e.exercise_id);
    if (new Set(ids).size !== ids.length) {
      ctx.addIssue({
        code: "custom",
        message: `${day.day_of_week}: an exercise appears more than once`,
        path: ["exercises"],
      });
    }
  });

export const TrainingPlan = z
  .strictObject({
    days: z.array(TrainingDay).min(1).max(7),
    /** at most 3 sentences on how the plan fits the goal; no medical claims */
    rationale: z.string().min(1).max(PLAN_LIMITS.rationaleLength),
  })
  .superRefine((plan, ctx) => {
    const days = plan.days.map((d) => d.day_of_week);
    if (new Set(days).size !== days.length) {
      ctx.addIssue({
        code: "custom",
        message: "day_of_week values must be distinct",
        path: ["days"],
      });
    }
  });

// --- The stored plan as the API returns it (GET /api/v1/training-plans/…) ----------------------

/**
 * `active`: the member's current plan (at most one per member). `superseded`: an earlier active
 * plan, kept as history (FR-02). `needs_review`: the generator could not produce a valid plan
 * after one repair; nothing is shown to the member until a trainer checks it (ADR-0004
 * amendment, M3 S4).
 *
 * M4 S5 (controlled modification): `proposed` is a change stored but not active until the member
 * confirms it (at most one per member); confirming makes it `active` and supersedes the plan it
 * was based on. `declined`: the member said no. `expired`: the plan it was based on was replaced
 * (regeneration, or another change confirmed) before the member decided. Such versions stay in
 * the history, readable, and never become active.
 */
export const PlanStatus = z.enum([
  "active",
  "needs_review",
  "superseded",
  "proposed",
  "declined",
  "expired",
]);

export const PLAN_ISSUE_CODES = [
  /** the provider could not produce output in the plan format (e.g. truncated, schema error) */
  "generation_failed",
  /** the output did not parse as a TrainingPlan (types, bounds, missing fields) */
  "schema",
  "reps_or_duration",
  "days_distinct",
  "duplicate_exercise",
  /** exercise_id is not in the approved catalogue */
  "catalogue",
  /** the exercise needs equipment the member does not have */
  "equipment",
  /** number of days differs from days_per_week */
  "days_count",
  /** reps vs duration does not match the catalogue's `prescription` */
  "prescription",
  /** estimated session length exceeds session_minutes */
  "session_length",
  /** rationale, focus or progression used medical wording (diagnose, injury, pain, rehab...) */
  "medical_claim",
  /** a requested change names a day or exercise that is not in the plan */
  "edit_target",
  /** a requested change leaves the plan as it was */
  "no_change",
] as const;
export const PlanIssueCode = z.enum(PLAN_ISSUE_CODES);

/** Why a generated plan was rejected. Messages come from the validator, never from the model. */
export const PlanValidationIssue = z.strictObject({
  code: PlanIssueCode,
  message: z.string().min(1).max(500),
});

export const MAX_PLAN_ISSUES = 50;

// --- Controlled modification (FR-02, FR-10) ---------------------------------------------------

/**
 * Who a plan version came from. `generated`: the plan generator. `member_modification`: the
 * member changed it. `adjustment_rule`: a rule-based adjustment from recorded history (FR-10).
 * `assistant`: the coaching assistant (FR-09). `trainer`: the member's assigned trainer (FR-11,
 * ADR-0016 §4). Everything but `generated` is a change to the parent version; only the member's
 * own change and their trainer's are applied at once, the rest wait for the member to confirm.
 */
export const PLAN_SOURCES = [
  "generated",
  "member_modification",
  "adjustment_rule",
  "assistant",
  "trainer",
] as const;
export const PlanSource = z.enum(PLAN_SOURCES);

export const MODIFICATION_LIMITS = { edits: { min: 1, max: 8 }, reasonLength: 200 } as const;

/**
 * One change to one exercise of the plan. `swap` replaces `exercise_id` with `new_exercise_id`
 * (sets, rest and the reps or duration carry over where they apply; anything given overrides).
 * `adjust` changes sets, reps or duration, or rest of the exercise as it is. A `null` field is
 * "leave as it is". The API validates the result like a generated plan and rejects, never fixes.
 */
export const PlanEdit = z
  .strictObject({
    kind: z.enum(["swap", "adjust"]),
    day_of_week: DayOfWeek,
    /** the exercise as it is in the plan today */
    exercise_id: ExerciseId,
    /** swap only: the catalogue exercise that replaces it */
    new_exercise_id: ExerciseId.nullable().default(null),
    sets: between(PLAN_LIMITS.sets).nullable().default(null),
    reps: between(PLAN_LIMITS.reps).nullable().default(null),
    duration_s: between(PLAN_LIMITS.duration_s).nullable().default(null),
    rest_s: between(PLAN_LIMITS.rest_s).nullable().default(null),
    /** swap only: the new exercise's progression line (a default is used when null) */
    progression: z.string().min(1).max(PLAN_LIMITS.progressionLength).nullable().default(null),
  })
  .superRefine((edit, ctx) => {
    if (edit.kind === "swap" && edit.new_exercise_id === null) {
      ctx.addIssue({
        code: "custom",
        message: "a swap needs new_exercise_id",
        path: ["new_exercise_id"],
      });
    }
    if (edit.kind === "adjust" && (edit.new_exercise_id !== null || edit.progression !== null)) {
      ctx.addIssue({
        code: "custom",
        message: "an adjustment cannot name a new exercise or progression text",
        path: ["kind"],
      });
    }
  });

/** POST /training-plans/modifications */
export const PlanModificationRequest = z.strictObject({
  edits: z.array(PlanEdit).min(MODIFICATION_LIMITS.edits.min).max(MODIFICATION_LIMITS.edits.max),
  /** why the member wants it; optional, shown in the version history */
  reason: z.string().min(1).max(MODIFICATION_LIMITS.reasonLength).nullable().default(null),
  /** true: save and activate now. false: store a proposal the member confirms afterwards. */
  apply: z.boolean().default(false),
});

/** What one edit changed, computed by the server from the two versions (never from the request). */
export const PlanChangeRecord = z.strictObject({
  /** `swap` when the exercise differs, else `adjust` */
  kind: z.enum(["swap", "adjust"]),
  day_of_week: DayOfWeek,
  before: PlannedExercise,
  after: PlannedExercise,
});

export const TrainingPlanResource = z
  .strictObject({
    id: z.string().uuid(),
    /** 1, 2, 3… per member, one per generation (including `needs_review` ones) */
    version: z.number().int().positive(),
    status: PlanStatus,
    /** the prompt that produced it, e.g. "plan-v1" (FR-13) */
    prompt_version: z.string().min(1).max(64),
    model: z.string().min(1).max(128),
    created_at: z.string().datetime({ offset: true }),
    /** empty unless `needs_review` */
    validation_issues: z.array(PlanValidationIssue).max(MAX_PLAN_ISSUES),
    /** null exactly when `needs_review`: a rejected draft is never shown to the member */
    plan: TrainingPlan.nullable(),
    /** who made this version */
    source: PlanSource,
    /** why: the member's note, or the rule's or the assistant's stated reason */
    reason: z.string().min(1).max(MODIFICATION_LIMITS.reasonLength).nullable(),
    /** the version a change was made from; null for generated versions */
    parent_plan_id: z.string().uuid().nullable(),
    /** what differs from the parent; empty exactly when `generated` */
    changes: z.array(PlanChangeRecord).max(MODIFICATION_LIMITS.edits.max),
    /** when the member confirmed or declined a proposal; null otherwise */
    decided_at: z.string().datetime({ offset: true }).nullable(),
  })
  .superRefine((resource, ctx) => {
    const review = resource.status === "needs_review";
    if (review !== (resource.plan === null)) {
      ctx.addIssue({
        code: "custom",
        message: "plan must be null exactly when status is needs_review",
        path: ["plan"],
      });
    }
    if (review !== resource.validation_issues.length > 0) {
      ctx.addIssue({
        code: "custom",
        message: "validation_issues must be non-empty exactly when status is needs_review",
        path: ["validation_issues"],
      });
    }
    if ((resource.source === "generated") !== (resource.changes.length === 0)) {
      ctx.addIssue({
        code: "custom",
        message: "changes must be empty exactly when source is generated",
        path: ["changes"],
      });
    }
  });

export type DayOfWeek = z.infer<typeof DayOfWeek>;
export type PlannedExercise = z.infer<typeof PlannedExercise>;
export type TrainingDay = z.infer<typeof TrainingDay>;
export type TrainingPlan = z.infer<typeof TrainingPlan>;
export type PlanStatus = z.infer<typeof PlanStatus>;
export type PlanIssueCode = z.infer<typeof PlanIssueCode>;
export type PlanValidationIssue = z.infer<typeof PlanValidationIssue>;
export type PlanSource = z.infer<typeof PlanSource>;
export type PlanEdit = z.infer<typeof PlanEdit>;
export type PlanEditInput = z.input<typeof PlanEdit>;
export type PlanModificationRequest = z.infer<typeof PlanModificationRequest>;
export type PlanChangeRecord = z.infer<typeof PlanChangeRecord>;
export type TrainingPlanResource = z.infer<typeof TrainingPlanResource>;
