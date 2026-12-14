import { describe, expect, it } from "vitest";
import {
  AuditEventView,
  EscalationResolveRequest,
  EscalationView,
  GymJoinRequest,
  GymMembershipView,
  MemberEscalationRequest,
  MemberEscalationView,
  TrainerEscalationRequest,
  TrainerExerciseSummary,
  TrainerMemberDetail,
  TrainerMemberSummary,
  TrainerSessionSummary,
  TrainerPlanModificationRequest,
} from "../src";

const ID = "11111111-1111-4111-8111-111111111111";
const AT = "2026-12-14T10:00:00+00:00";

describe("gym join request", () => {
  const ok = { join_code: "ABCDEFGHJK", display_name: "  Sam  ", sharing_consent: true };

  it("trims the display name", () => {
    expect(GymJoinRequest.parse(ok).display_name).toBe("Sam");
  });

  it.each([
    { sharing_consent: false },
    { display_name: "   " },
    { display_name: "x".repeat(41) },
    { join_code: "abcdefghjk" },
    { join_code: "ABCDEFGHI0" },
    { extra: 1 },
  ])("refuses %o", (bad) => {
    expect(GymJoinRequest.safeParse({ ...ok, ...bad }).success).toBe(false);
  });
});

describe("membership view", () => {
  it("allows a legacy membership without a name or consent", () => {
    const view = {
      id: ID,
      gym_id: ID,
      user_id: ID,
      role: "member",
      display_name: null,
      status: "active",
      sharing_consented_at: null,
      joined_at: AT,
    };
    expect(GymMembershipView.safeParse(view).success).toBe(true);
  });
});

describe("audit event", () => {
  const event = {
    id: ID,
    created_at: AT,
    actor_id: null,
    actor_role: "system",
    action: "membership.status_changed",
    target_type: "membership",
    target_id: ID,
    gym_id: ID,
    metadata: { to_status: "paused", member_ids: [ID], edits: 2, has_note: true, plan_id: null },
  };

  it("accepts ids, codes, numbers and booleans", () => {
    expect(AuditEventView.safeParse(event).success).toBe(true);
  });

  it.each([
    { action: "status_changed" },
    { metadata: { nested: { a: 1 } } },
    { metadata: { "Display Name": "x" } },
    { actor_role: "owner" },
  ])("refuses %o", (bad) => {
    expect(AuditEventView.safeParse({ ...event, ...bad }).success).toBe(false);
  });
});

describe("escalation", () => {
  const escalation = {
    id: ID,
    gym_id: ID,
    member_id: ID,
    source: "member_request",
    reason_code: "plan_review",
    note: "Could you look at Mondays?",
    status: "open",
    resolution_code: null,
    resolution_note: null,
    plan_id: null,
    created_at: AT,
    updated_at: AT,
    resolved_by: null,
    resolved_at: null,
  };

  it("parses an open member request", () => {
    expect(EscalationView.safeParse(escalation).success).toBe(true);
  });

  it("keeps notes to 280 characters and reasons to codes", () => {
    expect(EscalationView.safeParse({ ...escalation, note: "x".repeat(281) }).success).toBe(false);
    expect(EscalationView.safeParse({ ...escalation, reason_code: "Knee pain" }).success).toBe(
      false,
    );
  });
});

describe("trainer and escalation requests", () => {
  const edit = { kind: "adjust", day_of_week: "monday", exercise_id: "bodyweight_squat", sets: 4 };

  it("needs a reason for a trainer plan change", () => {
    expect(
      TrainerPlanModificationRequest.safeParse({ edits: [edit], reason: " Ease in " }).data?.reason,
    ).toBe("Ease in");
    for (const reason of [undefined, "", "   ", "x".repeat(201)]) {
      expect(TrainerPlanModificationRequest.safeParse({ edits: [edit], reason }).success).toBe(
        false,
      );
    }
    expect(TrainerPlanModificationRequest.safeParse({ edits: [], reason: "x" }).success).toBe(
      false,
    );
  });

  it("takes only fixed reason and resolution codes and short notes", () => {
    expect(MemberEscalationRequest.parse({ reason_code: "plan_too_hard" })).toEqual({
      reason_code: "plan_too_hard",
      note: null,
      gym_id: null,
    });
    for (const bad of [
      { reason_code: "my knee hurts" },
      { reason_code: "other", note: "x".repeat(281) },
      { reason_code: "other", note: "  " },
    ]) {
      expect(MemberEscalationRequest.safeParse(bad).success).toBe(false);
    }
    expect(EscalationResolveRequest.safeParse({ resolution_code: "advice_given" }).success).toBe(
      true,
    );
    expect(EscalationResolveRequest.safeParse({ resolution_code: "fixed" }).success).toBe(false);
    expect(
      TrainerEscalationRequest.safeParse({ member_id: ID, reason_code: "technique_question" })
        .success,
    ).toBe(true);
  });

  it("shows the member codes, the safety flag and the trainer's answer, never their own note", () => {
    const view = {
      id: ID,
      gym_id: ID,
      source: "member_request",
      reason_code: "pain_or_discomfort",
      status: "open",
      created_at: AT,
      resolution_code: null,
      resolution_note: null,
      resolved_at: null,
      safety_notice: true,
    };
    expect(MemberEscalationView.safeParse(view).success).toBe(true);
    expect(MemberEscalationView.safeParse({ ...view, note: "x" }).success).toBe(false);
    expect(MemberEscalationView.safeParse({ ...view, resolved_by: ID }).success).toBe(false);
    const resolved = {
      ...view,
      status: "resolved",
      resolution_code: "advice_given",
      resolution_note: "Lower the depth this week.",
      resolved_at: AT,
    };
    expect(MemberEscalationView.safeParse(resolved).success).toBe(true);
    expect(
      MemberEscalationView.safeParse({ ...resolved, resolution_note: "x".repeat(281) }).success,
    ).toBe(false);
  });
});

describe("trainer member views", () => {
  const row = {
    member_id: ID,
    gym_id: ID,
    display_name: "Sam",
    membership_status: "active",
    assigned_at: AT,
    last_completed_at: null,
    sessions_last_30_days: 0,
    open_escalations: 0,
    plan_status: "none",
  };

  it("accepts a member without workouts or a plan", () => {
    expect(TrainerMemberSummary.safeParse(row).success).toBe(true);
  });

  it("has no room for nutrition, chats or consent records", () => {
    for (const extra of [{ allergies: [] }, { nutrition: {} }, { chat_consent: true }]) {
      expect(TrainerMemberSummary.safeParse({ ...row, ...extra }).success).toBe(false);
    }
    const keys = Object.keys(TrainerMemberDetail.shape);
    expect(keys.sort()).toEqual(
      ["current_plan", "member", "plan_versions", "progress", "recent_sessions"].sort(),
    );
  });

  it("gives trainers workout summaries without the member's free-text notes", () => {
    const session = {
      session_id: ID,
      started_at: "2026-12-10T09:00:00Z",
      completed_at: "2026-12-10T09:30:00Z",
      exercises: [],
      perceived_difficulty: 6,
    };
    expect(TrainerSessionSummary.parse(session)).toEqual(session);
    expect(TrainerSessionSummary.safeParse({ ...session, note: null }).success).toBe(false);
    expect(Object.keys(TrainerSessionSummary.shape)).not.toContain("note");
    expect(Object.keys(TrainerExerciseSummary.shape)).not.toContain("note");
    expect(TrainerMemberDetail.shape.recent_sessions.element).toBe(TrainerSessionSummary);
  });
});
