import { describe, expect, it } from "vitest";
import { AdjustmentSuggestion, AdjustmentSuggestions, ProgressSummary } from "../src";

const SESSION = "11111111-1111-4111-8111-111111111111";
const PLAN = "22222222-2222-4222-8222-222222222222";
const squat = (reps: number) => ({
  exercise_id: "bodyweight_squat",
  sets: 3,
  reps,
  duration_s: null,
  rest_s: 60,
  progression: "Add a rep a week.",
});
const cited = () => ({
  session_id: SESSION,
  completed_at: "2026-12-01T10:00:00+00:00",
  sets_recorded: 3,
  total_reps: 30,
  total_duration_s: 0,
  perceived_difficulty: null,
});
const suggestion = () => ({
  rule_id: "progress.two_full_sessions",
  exercise_id: "bodyweight_squat",
  day_of_week: "monday",
  sessions: [cited(), cited()],
  before: squat(10),
  after: squat(11),
  summary: "You recorded all 3 planned sets of 10 reps in your last 2 workouts.",
});
const summary = () => ({
  weeks: 8,
  since: "2026-10-19T00:00:00+00:00",
  until: "2026-12-12T10:00:00+00:00",
  consistency: {
    sessions_completed: 2,
    active_days: 2,
    target_days_per_week: 3,
    weeks_at_target: 0,
    weeks_detail: [{ week_start: "2026-12-07", sessions_completed: 2 }],
  },
  completion: {
    sessions_started: 3,
    sessions_completed: 2,
    exercises_recorded: 2,
    exercises_skipped: 0,
  },
  exercises: [
    {
      exercise_id: "bodyweight_squat",
      sessions_done: 2,
      sessions_skipped: 0,
      total_sets: 6,
      total_reps: 60,
      total_duration_s: 0,
      cue_count: 1,
      cue_counts: { "squat.depth.shallow": 1 },
      points: [
        {
          session_id: SESSION,
          completed_at: "2026-12-01T10:00:00+00:00",
          skipped: false,
          tracked: true,
          set_count: 3,
          total_reps: 30,
          total_duration_s: 0,
          cue_count: 1,
          perceived_difficulty: 7,
        },
      ],
    },
  ],
});

describe("ProgressSummary (FR-10)", () => {
  it("accepts a summary of recorded activity", () => {
    expect(ProgressSummary.safeParse(summary()).success).toBe(true);
  });

  it("is closed: nothing rides along", () => {
    expect(ProgressSummary.safeParse({ ...summary(), strength_gain: 4 }).success).toBe(false);
  });

  it("limits the window to 1..26 weeks", () => {
    expect(ProgressSummary.safeParse({ ...summary(), weeks: 0 }).success).toBe(false);
    expect(ProgressSummary.safeParse({ ...summary(), weeks: 27 }).success).toBe(false);
  });

  it("rejects a malformed cue rule id", () => {
    const bad = summary();
    bad.exercises[0]!.cue_counts = { "Not A Rule": 1 } as never;
    expect(ProgressSummary.safeParse(bad).success).toBe(false);
  });
});

describe("AdjustmentSuggestions (FR-10)", () => {
  it("accepts a suggestion that cites two sessions", () => {
    expect(AdjustmentSuggestion.safeParse(suggestion()).success).toBe(true);
  });

  it("knows only the declared rules", () => {
    expect(
      AdjustmentSuggestion.safeParse({ ...suggestion(), rule_id: "progress.invented" }).success,
    ).toBe(false);
  });

  it("cites at most two sessions", () => {
    const three = { ...suggestion(), sessions: [cited(), cited(), cited()] };
    expect(AdjustmentSuggestion.safeParse(three).success).toBe(false);
  });

  it("accepts the empty answer and a pending proposal with its citations", () => {
    const empty = { plan_id: null, suggestions: [], pending: null, blocked: false };
    expect(AdjustmentSuggestions.safeParse(empty).success).toBe(true);
    const { rule_id, exercise_id, day_of_week, sessions } = suggestion();
    const pending = {
      plan_id: PLAN,
      suggestions: [],
      pending: { plan_id: PLAN, citations: [{ rule_id, exercise_id, day_of_week, sessions }] },
      blocked: true,
    };
    expect(AdjustmentSuggestions.safeParse(pending).success).toBe(true);
  });
});
