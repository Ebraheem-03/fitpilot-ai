import { describe, expect, it } from "vitest";
import { AccountDeletionRequest, AccountExport, ExportedEscalation } from "../src";

const ID = "11111111-1111-4111-8111-111111111111";
const AT = "2026-12-14T10:00:00+00:00";

const empty = {
  format_version: 1,
  exported_at: AT,
  account: { id: ID, role: "member", status: "active", created_at: AT },
  profile: null,
  consents: { tracking_data: null, chat_storage: null, chat_history_cleared_at: null },
  training_plans: [],
  workout_sessions: [],
  performance_records: [],
  nutrition_preferences: null,
  meal_plans: [],
  coach_conversations: [],
  gym_memberships: [],
  escalations: [],
};

describe("account export", () => {
  it("accepts an account that holds nothing yet", () => {
    expect(AccountExport.safeParse(empty).success).toBe(true);
  });

  it("refuses unknown sections and other format versions", () => {
    expect(AccountExport.safeParse({ ...empty, emails: [] }).success).toBe(false);
    expect(AccountExport.safeParse({ ...empty, format_version: 2 }).success).toBe(false);
  });

  it("carries a session with its summary and event counts", () => {
    const session = {
      id: ID,
      status: "started",
      training_plan_id: null,
      plan_day_index: null,
      gym_id: null,
      started_at: AT,
      completed_at: null,
      perceived_difficulty: null,
      note: null,
      summary: null,
      event_counts: {
        total: 1,
        rep_completed: 1,
        feedback_shown: 0,
        feedback_acknowledged: 0,
        feedback_dismissed: 0,
        tracking_degraded: 0,
        set_completed: 0,
        set_logged: 0,
        exercise_skipped: 0,
      },
    };
    expect(AccountExport.safeParse({ ...empty, workout_sessions: [session] }).success).toBe(true);
  });

  it("exports escalations without another person's id (no resolved_by)", () => {
    const escalation = {
      id: ID,
      gym_id: ID,
      member_id: ID,
      source: "member_request",
      reason_code: "plan_too_hard",
      note: "my note",
      status: "resolved",
      resolution_code: "advice_given",
      resolution_note: "the trainer's answer",
      plan_id: null,
      created_at: AT,
      updated_at: AT,
      resolved_at: AT,
    };
    expect(ExportedEscalation.parse(escalation)).toEqual(escalation);
    expect(AccountExport.safeParse({ ...empty, escalations: [escalation] }).success).toBe(true);
    const withTrainer = { ...escalation, resolved_by: ID };
    expect(AccountExport.safeParse({ ...empty, escalations: [withTrainer] }).success).toBe(false);
  });
});

describe("account deletion request", () => {
  it("needs the literal word DELETE", () => {
    expect(AccountDeletionRequest.safeParse({ confirm: "DELETE" }).success).toBe(true);
    for (const bad of [{}, { confirm: "delete" }, { confirm: "DELETE", extra: 1 }]) {
      expect(AccountDeletionRequest.safeParse(bad).success).toBe(false);
    }
  });
});
