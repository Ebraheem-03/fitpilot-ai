import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ChangeOutcome, GenerateOutcome } from "@/lib/api-plans";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const generatePlan = vi.fn<(key: string) => Promise<GenerateOutcome>>();
const modifyPlan = vi.fn<(key: string, request: unknown) => Promise<ChangeOutcome>>();
const decideProposal = vi.fn<(id: string, decision: string) => Promise<ChangeOutcome>>();
vi.mock("@/lib/api-plans", () => ({
  generatePlan,
  modifyPlan,
  decideProposal,
  isPlanId: (id: string) => /^[0-9a-f-]{36}$/.test(id),
}));

const { decideProposalAction, generatePlanAction, proposeChangeAction } = await import("./actions");
const IDLE = { status: "idle" } as const;
const form = (key?: string) => {
  const f = new FormData();
  if (key !== undefined) f.set("idempotency_key", key);
  return f;
};
const resource = (status: "active" | "needs_review") => ({ id: "p1", version: 4, status }) as never;

beforeEach(() => {
  generatePlan.mockReset();
  modifyPlan.mockReset();
  decideProposal.mockReset();
  revalidatePath.mockClear();
});

describe("generatePlanAction", () => {
  it("rejects a missing or malformed idempotency key without calling the API", async () => {
    for (const bad of [undefined, "short", "has spaces in it!!"]) {
      expect(await generatePlanAction(IDLE, form(bad))).toMatchObject({
        status: "error",
        code: "unknown",
      });
    }
    expect(generatePlan).not.toHaveBeenCalled();
  });

  it("passes the key through, refreshes the plan page and reports an active plan", async () => {
    generatePlan.mockResolvedValue({ ok: true, plan: resource("active"), replayed: false });
    const state = await generatePlanAction(IDLE, form("key-12345678"));
    expect(generatePlan).toHaveBeenCalledWith("key-12345678");
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan");
    expect(state).toEqual({
      status: "done",
      planStatus: "active",
      planId: "p1",
      version: 4,
      replayed: false,
    });
  });

  it("reports needs_review as such and flags replays", async () => {
    generatePlan.mockResolvedValue({ ok: true, plan: resource("needs_review"), replayed: true });
    expect(await generatePlanAction(IDLE, form("key-12345678"))).toMatchObject({
      planStatus: "needs_review",
      replayed: true,
    });
  });

  it("returns known failures as data, with the wait, and does not refresh the page", async () => {
    generatePlan.mockResolvedValue({ ok: false, code: "coach_busy", retryAfterS: 30 });
    expect(await generatePlanAction(IDLE, form("key-12345678"))).toEqual({
      status: "error",
      code: "coach_busy",
      retryAfterS: 30,
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("turns an unexpected API failure into a generic error, but lets a redirect through", async () => {
    generatePlan.mockRejectedValueOnce(new Error("boom"));
    expect(await generatePlanAction(IDLE, form("key-12345678"))).toMatchObject({
      code: "unknown",
    });
    generatePlan.mockRejectedValueOnce(new Error("REDIRECT:/session-expired"));
    await expect(generatePlanAction(IDLE, form("key-12345678"))).rejects.toThrow("REDIRECT");
  });
});

const PLAN_ID = "0b0f7a3e-4b1c-4a55-9d63-8f0c8d1c2a11";
const changeForm = (fields: Record<string, string | undefined> = {}) => {
  const f = new FormData();
  const all = {
    idempotency_key: "key-12345678",
    kind: "adjust",
    day_of_week: "monday",
    exercise_id: "bodyweight_squat",
    sets: "4",
    reps: "10",
    duration_s: "",
    rest_s: "60",
    reason: "",
    ...fields,
  };
  for (const [k, v] of Object.entries(all)) if (v !== undefined) f.set(k, v);
  return f;
};
const CHANGE_IDLE = { status: "idle" } as const;
const proposed = (version = 2, replayed = false): ChangeOutcome => ({
  ok: true,
  plan: { id: PLAN_ID, version } as never,
  replayed,
});

describe("proposeChangeAction", () => {
  it("stores the member's edit as a proposal (apply false) and refreshes the plan pages", async () => {
    modifyPlan.mockResolvedValue(proposed());
    const state = await proposeChangeAction(CHANGE_IDLE, changeForm({ reason: " Too easy " }));
    expect(modifyPlan).toHaveBeenCalledWith("key-12345678", {
      edits: [
        {
          kind: "adjust",
          day_of_week: "monday",
          exercise_id: "bodyweight_squat",
          new_exercise_id: null,
          sets: 4,
          reps: 10,
          duration_s: null,
          rest_s: 60,
          progression: null,
        },
      ],
      reason: "Too easy",
      apply: false,
    });
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan", "layout");
    expect(state).toEqual({ status: "proposed", planId: PLAN_ID, version: 2, replayed: false });
  });

  it("a swap sends only the new exercise, never the old numbers", async () => {
    modifyPlan.mockResolvedValue(proposed());
    await proposeChangeAction(
      CHANGE_IDLE,
      changeForm({ kind: "swap", new_exercise_id: "reverse_lunge" }),
    );
    expect(modifyPlan.mock.calls[0]![1]).toMatchObject({
      edits: [
        {
          kind: "swap",
          new_exercise_id: "reverse_lunge",
          sets: null,
          reps: null,
          duration_s: null,
          rest_s: null,
        },
      ],
    });
  });

  it("never calls the API for a malformed key or numbers outside the plan bounds", async () => {
    expect(
      await proposeChangeAction(CHANGE_IDLE, changeForm({ idempotency_key: "short" })),
    ).toMatchObject({ code: "unknown" });
    for (const bad of [
      { sets: "7" },
      { sets: "abc" },
      { rest_s: "5" },
      { exercise_id: "Not A Slug" },
    ]) {
      expect(await proposeChangeAction(CHANGE_IDLE, changeForm(bad))).toMatchObject({
        status: "error",
        code: "bad_input",
      });
    }
    expect(await proposeChangeAction(CHANGE_IDLE, changeForm({ kind: "swap" }))).toMatchObject({
      code: "bad_input", // a swap without a new exercise
    });
    expect(modifyPlan).not.toHaveBeenCalled();
  });

  it("returns the validator's issues as data and does not refresh", async () => {
    const issues = [
      { code: "equipment", message: "monday: dumbbell_row needs dumbbells" },
    ] as const;
    modifyPlan.mockResolvedValue({
      ok: false,
      code: "invalid",
      issues: [...issues],
      retryAfterS: null,
    });
    expect(await proposeChangeAction(CHANGE_IDLE, changeForm())).toEqual({
      status: "error",
      code: "invalid",
      issues,
      retryAfterS: null,
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("turns an unexpected failure into a generic error but lets a redirect through", async () => {
    modifyPlan.mockRejectedValueOnce(new Error("boom"));
    expect(await proposeChangeAction(CHANGE_IDLE, changeForm())).toMatchObject({ code: "unknown" });
    modifyPlan.mockRejectedValueOnce(new Error("REDIRECT:/session-expired"));
    await expect(proposeChangeAction(CHANGE_IDLE, changeForm())).rejects.toThrow("REDIRECT");
  });
});

describe("decideProposalAction", () => {
  const decision = (fields: Record<string, string | undefined>) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(fields)) if (v !== undefined) f.set(k, v);
    return f;
  };
  it("accepts and declines through the API and reports the version the server returned", async () => {
    decideProposal.mockResolvedValue(proposed(5));
    expect(
      await decideProposalAction(CHANGE_IDLE, decision({ plan_id: PLAN_ID, decision: "confirm" })),
    ).toEqual({ status: "confirmed", version: 5 });
    expect(decideProposal).toHaveBeenLastCalledWith(PLAN_ID, "confirm");
    expect(
      await decideProposalAction(CHANGE_IDLE, decision({ plan_id: PLAN_ID, decision: "decline" })),
    ).toEqual({ status: "declined", version: 5 });
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan", "layout");
  });

  it("rejects a bad id or decision without calling the API", async () => {
    for (const bad of [
      { plan_id: "../etc", decision: "confirm" },
      { plan_id: PLAN_ID, decision: "apply" },
      { plan_id: PLAN_ID },
    ]) {
      expect(await decideProposalAction(CHANGE_IDLE, decision(bad))).toMatchObject({
        status: "error",
        code: "unknown",
      });
    }
    expect(decideProposal).not.toHaveBeenCalled();
  });

  it("reports a refusal as such: the plan is not claimed to have changed", async () => {
    decideProposal.mockResolvedValue({
      ok: false,
      code: "proposal_not_pending",
      issues: [],
      retryAfterS: null,
    });
    const state = await decideProposalAction(
      CHANGE_IDLE,
      decision({ plan_id: PLAN_ID, decision: "confirm" }),
    );
    expect(state).toMatchObject({ status: "error", code: "proposal_not_pending" });
    expect(revalidatePath).not.toHaveBeenCalled();
  });
});
