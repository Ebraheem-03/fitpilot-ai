import { describe, expect, it } from "vitest";
import { AuditEventView, EscalationView, GymJoinRequest, GymMembershipView } from "../src";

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
