import { beforeEach, describe, expect, it, vi } from "vitest";
import { ESCALATION, MEMBER, escalation, planResource } from "@/lib/testing/gym-fixtures";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const changeMemberPlan = vi.fn();
const acknowledgeEscalation = vi.fn();
const resolveEscalation = vi.fn();
const raiseEscalation = vi.fn();
vi.mock("@/lib/api-trainer", () => ({
  changeMemberPlan,
  acknowledgeEscalation,
  resolveEscalation,
  raiseEscalation,
}));
vi.mock("@/lib/api-gym", () => ({ isUuid: (id: string) => /^[0-9a-f-]{36}$/.test(id) }));

const { acknowledgeAction, changeMemberPlanAction, raiseEscalationAction, resolveAction } =
  await import("./actions");
const IDLE = { status: "idle" } as const;
const form = (fields: Record<string, string>) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
};
const adjust = {
  member_id: MEMBER,
  idempotency_key: "key-12345678",
  target: "monday|bodyweight_squat",
  kind: "adjust",
  sets: "2",
  reps: "10",
  rest_s: "60",
  reason: " Shorter Mondays. ",
};

beforeEach(() => {
  for (const m of [
    changeMemberPlan,
    acknowledgeEscalation,
    resolveEscalation,
    raiseEscalation,
    revalidatePath,
  ])
    m.mockReset();
});

describe("changeMemberPlanAction", () => {
  it("builds one contract edit with the reason and passes the idempotency key", async () => {
    changeMemberPlan.mockResolvedValue({
      ok: true,
      plan: planResource({ version: 4 }),
      replayed: false,
    });
    const state = await changeMemberPlanAction(IDLE, form(adjust));
    expect(changeMemberPlan).toHaveBeenCalledWith(MEMBER, "key-12345678", {
      edits: [
        {
          kind: "adjust",
          day_of_week: "monday",
          exercise_id: "bodyweight_squat",
          new_exercise_id: null,
          sets: 2,
          reps: 10,
          duration_s: null,
          rest_s: 60,
          progression: null,
        },
      ],
      reason: "Shorter Mondays.",
    });
    expect(state).toEqual({ status: "changed", version: 4, replayed: false });
    expect(revalidatePath).toHaveBeenCalledWith(`/app/trainer/members/${MEMBER}`);
  });

  it("sends a swap without numbers", async () => {
    changeMemberPlan.mockResolvedValue({ ok: true, plan: planResource(), replayed: true });
    await changeMemberPlanAction(
      IDLE,
      form({ ...adjust, kind: "swap", new_exercise_id: "reverse_lunge" }),
    );
    expect(changeMemberPlan.mock.calls[0]![2].edits[0]).toMatchObject({
      kind: "swap",
      new_exercise_id: "reverse_lunge",
      sets: null,
      reps: null,
      rest_s: null,
    });
  });

  it("refuses a missing reason, an over-long one, a bad key or member locally", async () => {
    for (const bad of [
      { ...adjust, reason: "  " },
      { ...adjust, reason: "x".repeat(201) },
      { ...adjust, sets: "9" },
      { ...adjust, target: "funday|squat" },
    ]) {
      expect(await changeMemberPlanAction(IDLE, form(bad))).toMatchObject({ code: "bad_input" });
    }
    for (const bad of [
      { ...adjust, idempotency_key: "x" },
      { ...adjust, member_id: "../admin" },
    ]) {
      expect(await changeMemberPlanAction(IDLE, form(bad))).toMatchObject({ code: "unknown" });
    }
    expect(changeMemberPlan).not.toHaveBeenCalled();
  });

  it("returns the API's refusal with its issues and does not refresh", async () => {
    const issues = [{ code: "equipment", message: "needs a bench" }];
    changeMemberPlan.mockResolvedValue({ ok: false, code: "invalid", issues, retryAfterS: null });
    expect(await changeMemberPlanAction(IDLE, form(adjust))).toEqual({
      status: "error",
      code: "invalid",
      issues,
      retryAfterS: null,
    });
    expect(revalidatePath).not.toHaveBeenCalled();
    changeMemberPlan.mockRejectedValue(new Error("REDIRECT /session-expired"));
    await expect(changeMemberPlanAction(IDLE, form(adjust))).rejects.toThrow("REDIRECT");
  });
});

describe("escalation actions", () => {
  it("acknowledges and resolves with a fixed code and a trimmed note", async () => {
    acknowledgeEscalation.mockResolvedValue({ ok: true, data: escalation() });
    resolveEscalation.mockResolvedValue({ ok: true, data: escalation() });
    expect(await acknowledgeAction(ESCALATION)).toEqual({ ok: true });
    expect(
      await resolveAction({
        escalationId: ESCALATION,
        resolutionCode: "advice_given",
        note: " Rest. ",
      }),
    ).toEqual({ ok: true });
    expect(resolveEscalation).toHaveBeenCalledWith(ESCALATION, {
      resolution_code: "advice_given",
      note: "Rest.",
    });
    expect(
      await resolveAction({ escalationId: ESCALATION, resolutionCode: "done", note: "" }),
    ).toEqual({ ok: false, code: "invalid" });
    expect(await acknowledgeAction("x")).toEqual({ ok: false, code: "not_found" });
    expect(acknowledgeEscalation).toHaveBeenCalledTimes(1);
  });

  it("passes a 409 through and maps an outage to unknown", async () => {
    acknowledgeEscalation.mockResolvedValue({
      ok: false,
      status: 409,
      code: "escalation_resolved",
    });
    expect(await acknowledgeAction(ESCALATION)).toEqual({ ok: false, code: "escalation_resolved" });
    acknowledgeEscalation.mockRejectedValue(new Error("API responded 500"));
    expect(await acknowledgeAction(ESCALATION)).toEqual({ ok: false, code: "unknown" });
  });

  it("raises one for a member with a fixed reason", async () => {
    raiseEscalation.mockResolvedValue({ ok: true, data: escalation() });
    expect(
      await raiseEscalationAction(
        IDLE,
        form({ member_id: MEMBER, reason_code: "technique_question", note: "" }),
      ),
    ).toEqual({ status: "raised" });
    expect(raiseEscalation).toHaveBeenCalledWith({
      member_id: MEMBER,
      reason_code: "technique_question",
      note: null,
    });
    expect(
      await raiseEscalationAction(IDLE, form({ member_id: MEMBER, reason_code: "bad knee" })),
    ).toEqual({ status: "error", code: "invalid" });
  });
});
