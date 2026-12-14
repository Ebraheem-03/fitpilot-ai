import { describe, expect, it } from "vitest";
import {
  AdminAuditEvent,
  AdminMemberRow,
  GymAnalytics,
  GymCreateRequest,
  MyGymMemberships,
  RoleChangeRequest,
} from "../src";

const ID = "11111111-1111-4111-8111-111111111111";
const AT = "2026-12-14T10:00:00+00:00";

const row = {
  membership_id: ID,
  user_id: ID,
  display_name: "Sam",
  role: "member",
  status: "active",
  joined_at: AT,
  sharing_consent: true,
  trainer: { trainer_id: ID, display_name: "Coach", assignment_id: ID, assigned_at: AT },
  sessions_last_30_days: 3,
  last_workout_at: AT,
};

describe("admin member row", () => {
  it("accepts membership facts and engagement counts", () => {
    expect(AdminMemberRow.safeParse(row).success).toBe(true);
  });

  it.each(["profile", "allergies", "goal", "email", "nutrition"])(
    "refuses an extra %s field (no profile, nutrition or health data)",
    (key) => {
      expect(AdminMemberRow.safeParse({ ...row, [key]: "x" }).success).toBe(false);
    },
  );

  it("refuses a negative count", () => {
    expect(AdminMemberRow.safeParse({ ...row, sessions_last_30_days: -1 }).success).toBe(false);
  });
});

describe("role change", () => {
  it.each(["gym_admin", "platform_admin"])("never grants %s", (role) => {
    expect(RoleChangeRequest.safeParse({ role }).success).toBe(false);
  });

  it("makes a member a trainer and back", () => {
    expect(RoleChangeRequest.parse({ role: "trainer" }).role).toBe("trainer");
    expect(RoleChangeRequest.parse({ role: "member" }).role).toBe("member");
  });
});

describe("gym create", () => {
  it("trims the name and refuses an empty one", () => {
    expect(GymCreateRequest.parse({ name: "  Demo Gym " }).name).toBe("Demo Gym");
    expect(GymCreateRequest.safeParse({ name: "   " }).success).toBe(false);
  });
});

describe("my memberships", () => {
  it("holds at most one gym (M5: one gym per user)", () => {
    const m = {
      membership_id: ID,
      gym_id: ID,
      gym_name: "Demo Gym",
      display_name: "Sam",
      status: "active",
      sharing_consented_at: AT,
      joined_at: AT,
      trainer: { display_name: "Coach", assigned_at: AT },
    };
    expect(MyGymMemberships.safeParse({ memberships: [m] }).success).toBe(true);
    expect(MyGymMemberships.safeParse({ memberships: [m, m] }).success).toBe(false);
    // the member sees the trainer's chosen name only, not their id
    const withId = { ...m, trainer: { ...m.trainer, trainer_id: ID } };
    expect(MyGymMemberships.safeParse({ memberships: [withId] }).success).toBe(false);
  });
});

describe("admin audit event", () => {
  it("adds the actor's display name to the stored event and stays strict", () => {
    const event = {
      id: ID,
      created_at: AT,
      actor_id: ID,
      actor_role: "gym_admin",
      action: "membership.status_changed",
      target_type: "membership",
      target_id: ID,
      gym_id: ID,
      metadata: { from_status: "active", to_status: "paused" },
      actor_display_name: null,
    };
    expect(AdminAuditEvent.safeParse(event).success).toBe(true);
    expect(AdminAuditEvent.safeParse({ ...event, extra: 1 }).success).toBe(false);
  });
});

describe("gym analytics", () => {
  const weeks = Array.from({ length: 8 }, (_, i) => ({
    week_start: new Date(Date.UTC(2026, 9, 26 + 7 * i)).toISOString().slice(0, 10),
    sessions_completed: i,
  }));
  const analytics = {
    gym_id: ID,
    generated_at: AT,
    members_active: 2,
    members_paused: 1,
    members_cancelled: 0,
    trainers: 1,
    members_without_trainer: 1,
    sessions_per_week: weeks,
    open_escalations: 0,
  };

  it("is aggregates only, eight weeks", () => {
    expect(GymAnalytics.safeParse(analytics).success).toBe(true);
    expect(
      GymAnalytics.safeParse({ ...analytics, sessions_per_week: weeks.slice(1) }).success,
    ).toBe(false);
    expect(GymAnalytics.safeParse({ ...analytics, members: [] }).success).toBe(false);
  });
});
