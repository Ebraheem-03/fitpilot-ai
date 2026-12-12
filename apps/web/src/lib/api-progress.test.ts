import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ getAccessToken: async () => "tok" }));

const { getAdjustments, getProgress, proposeAdjustments } = await import("./api-progress");

const PLAN = "0b0f7a3e-4b1c-4a55-9d63-8f0c8d1c2a11";
const reply = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

const summary = {
  weeks: 4,
  since: "2026-11-16T00:00:00+00:00",
  until: "2026-12-12T10:00:00+00:00",
  consistency: {
    sessions_completed: 0,
    active_days: 0,
    target_days_per_week: null,
    weeks_at_target: null,
    weeks_detail: [],
  },
  completion: {
    sessions_started: 0,
    sessions_completed: 0,
    exercises_recorded: 0,
    exercises_skipped: 0,
  },
  exercises: [],
};
const proposal = {
  id: PLAN,
  version: 2,
  status: "proposed",
  prompt_version: "modification-v1",
  model: "none",
  created_at: "2026-12-12T10:00:00+00:00",
  validation_issues: [],
  source: "adjustment_rule",
  reason: "From your last two recorded workouts for 1 exercise.",
  parent_plan_id: "1b0f7a3e-4b1c-4a55-9d63-8f0c8d1c2a11",
  decided_at: null,
  changes: [],
  plan: null,
};

describe("progress API client", () => {
  beforeEach(() => vi.stubEnv("API_BASE_URL", "http://api.test"));
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("asks for the window and parses the summary with the shared contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(reply(200, summary));
    vi.stubGlobal("fetch", fetchMock);
    expect((await getProgress(4)).weeks).toBe(4);
    expect(fetchMock.mock.calls[0]![0]).toBe("http://api.test/api/v1/progress?weeks=4");
  });

  it("rejects a response that is not the contract (no silent coercion)", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply(200, { ...summary, strength: 3 })));
    await expect(getProgress()).rejects.toThrow();
  });

  it("reads the suggestions", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          reply(200, { plan_id: null, suggestions: [], pending: null, blocked: false }),
        ),
    );
    expect((await getAdjustments()).suggestions).toEqual([]);
  });

  it("proposes with a POST and no body, and says when it was a replay", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const withPlan = {
      rationale: "r",
      days: [
        {
          day_of_week: "monday",
          focus: "f",
          exercises: [
            {
              exercise_id: "plank",
              sets: 3,
              reps: null,
              duration_s: 35,
              rest_s: 60,
              progression: "p",
            },
          ],
        },
      ],
    };
    const change = (reps: number | null, duration: number | null) => ({
      exercise_id: "plank",
      sets: 3,
      reps,
      duration_s: duration,
      rest_s: 60,
      progression: "p",
    });
    const body = {
      ...proposal,
      plan: withPlan,
      changes: [
        {
          kind: "adjust",
          day_of_week: "monday",
          before: change(null, 30),
          after: change(null, 35),
        },
      ],
    };
    fetchMock
      .mockResolvedValueOnce(reply(201, body))
      .mockResolvedValueOnce(reply(200, body, { "Idempotent-Replayed": "true" }));

    const first = await proposeAdjustments();
    expect(first).toMatchObject({ ok: true, replayed: false });
    expect(await proposeAdjustments()).toMatchObject({ ok: true, replayed: true });
    const init = fetchMock.mock.calls[0]![1] as RequestInit;
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
    expect(fetchMock.mock.calls[0]![0]).toBe("http://api.test/api/v1/progress/adjustments/propose");
  });

  it.each(["no_adjustments", "proposal_pending", "plan_change_invalid", "plan_not_found"])(
    "returns the refusal %s as data",
    async (code) => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(reply(409, { detail: { code, message: "x" } })),
      );
      expect(await proposeAdjustments()).toEqual({ ok: false, code });
    },
  );

  it("throws on a failure the API does not explain", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply(500, { detail: "boom" })));
    await expect(proposeAdjustments()).rejects.toThrow("API responded 500");
  });
});
