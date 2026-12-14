import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ESCALATION,
  MEMBER,
  escalation,
  planResource,
  trainerDetail,
  trainerMember,
} from "@/lib/testing/gym-fixtures";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ getAccessToken: async () => "tok" }));

const {
  acknowledgeEscalation,
  changeMemberPlan,
  getTrainerMember,
  listTrainerEscalations,
  listTrainerMembers,
  raiseEscalation,
  resolveEscalation,
} = await import("./api-trainer");

const reply = (status: number, body?: unknown, headers: Record<string, string> = {}) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers });
const call = (fetch: ReturnType<typeof vi.fn>, i = 0) => {
  const [url, init] = fetch.mock.calls[i] as unknown as [string, RequestInit];
  return {
    url,
    method: init.method ?? "GET",
    body: init.body ? JSON.parse(String(init.body)) : null,
    headers: init.headers as Record<string, string>,
  };
};
const BASE = "http://api.test/api/v1";
const EDIT = {
  kind: "adjust" as const,
  day_of_week: "monday" as const,
  exercise_id: "bodyweight_squat",
  new_exercise_id: null,
  sets: 2,
  reps: 10,
  duration_s: null,
  rest_s: 60,
  progression: null,
};

describe("trainer API client", () => {
  beforeEach(() => vi.stubEnv("API_BASE_URL", "http://api.test"));
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("lists assigned members, and null when the API says this isn't a trainer", async () => {
    vi.stubGlobal("fetch", async () => reply(200, [trainerMember()]));
    expect((await listTrainerMembers())?.[0]?.display_name).toBe("Sam");
    vi.stubGlobal("fetch", async () => reply(404, { detail: { code: "not_found" } }));
    expect(await listTrainerMembers()).toBeNull();
  });

  it("reads a member's detail; another trainer's member or a bad id is null", async () => {
    const fetch = vi.fn(async () => reply(200, trainerDetail()));
    vi.stubGlobal("fetch", fetch);
    expect((await getTrainerMember(MEMBER))?.plan_versions).toHaveLength(2);
    expect(call(fetch).url).toBe(`${BASE}/trainer/members/${MEMBER}`);
    vi.stubGlobal("fetch", async () => reply(404, { detail: { code: "not_found" } }));
    expect(await getTrainerMember(MEMBER)).toBeNull();
    expect(await getTrainerMember("not-an-id")).toBeNull();
  });

  it("changes the plan with the Idempotency-Key, the edits and the reason", async () => {
    const fetch = vi.fn(async () => reply(201, { ...planResource(), source: "trainer" }));
    vi.stubGlobal("fetch", fetch);
    // a trainer version always has changes; the client parses with the contract and refuses this
    await expect(
      changeMemberPlan(MEMBER, "key-12345678", { edits: [EDIT], reason: "Shorter Mondays." }),
    ).rejects.toThrow();
    const changed = planResource({
      source: "trainer",
      reason: "Shorter Mondays.",
      parent_plan_id: ESCALATION,
      changes: [
        {
          kind: "adjust",
          day_of_week: "monday",
          before: { ...planResource().plan!.days[0]!.exercises[0]! },
          after: { ...planResource().plan!.days[0]!.exercises[0]!, sets: 2 },
        },
      ],
    });
    const ok = vi.fn(async () => reply(201, changed));
    vi.stubGlobal("fetch", ok);
    const result = await changeMemberPlan(MEMBER, "key-12345678", {
      edits: [EDIT],
      reason: "Shorter Mondays.",
    });
    expect(result).toMatchObject({ ok: true, replayed: false });
    const sent = call(ok);
    expect(sent.url).toBe(`${BASE}/trainer/members/${MEMBER}/plan-modifications`);
    expect(sent.method).toBe("POST");
    expect(sent.headers["Idempotency-Key"]).toBe("key-12345678");
    expect(sent.body).toEqual({ edits: [EDIT], reason: "Shorter Mondays." });
  });

  it("returns refused changes with the validator's issues and the wait", async () => {
    const issues = [{ code: "equipment", message: "needs a bench" }];
    vi.stubGlobal("fetch", async () =>
      reply(422, { detail: { code: "plan_change_invalid", issues } }),
    );
    expect(await changeMemberPlan(MEMBER, "key-12345678", { edits: [EDIT], reason: "x" })).toEqual({
      ok: false,
      code: "invalid",
      issues,
      retryAfterS: null,
    });
    vi.stubGlobal("fetch", async () =>
      reply(429, { detail: { code: "modification_limit_reached" } }, { "Retry-After": "120" }),
    );
    expect(
      await changeMemberPlan(MEMBER, "key-12345678", { edits: [EDIT], reason: "x" }),
    ).toMatchObject({ code: "modification_limit_reached", retryAfterS: 120 });
    vi.stubGlobal("fetch", async () => reply(500, {}));
    await expect(
      changeMemberPlan(MEMBER, "key-12345678", { edits: [EDIT], reason: "x" }),
    ).rejects.toThrow();
  });

  it("reads, acknowledges, resolves and raises escalations at the right endpoints", async () => {
    const fetch = vi.fn(async () => reply(200, [escalation()]));
    vi.stubGlobal("fetch", fetch);
    expect(await listTrainerEscalations("open")).toHaveLength(1);
    expect(call(fetch).url).toBe(`${BASE}/trainer/escalations?status=open`);

    const one = vi.fn(async () => reply(200, escalation({ status: "acknowledged" })));
    vi.stubGlobal("fetch", one);
    expect(await acknowledgeEscalation(ESCALATION)).toMatchObject({ ok: true });
    expect(call(one)).toMatchObject({
      url: `${BASE}/trainer/escalations/${ESCALATION}/acknowledge`,
      method: "POST",
    });

    await resolveEscalation(ESCALATION, { resolution_code: "advice_given", note: "Rest a day." });
    expect(call(one, 1)).toMatchObject({
      url: `${BASE}/trainer/escalations/${ESCALATION}/resolve`,
      body: { resolution_code: "advice_given", note: "Rest a day." },
    });

    await raiseEscalation({ member_id: MEMBER, reason_code: "technique_question", note: null });
    expect(call(one, 2)).toMatchObject({
      url: `${BASE}/trainer/escalations`,
      body: { member_id: MEMBER, reason_code: "technique_question", note: null },
    });

    vi.stubGlobal("fetch", async () => reply(409, { detail: { code: "escalation_resolved" } }));
    expect(await acknowledgeEscalation(ESCALATION)).toMatchObject({
      ok: false,
      code: "escalation_resolved",
    });
    expect(await acknowledgeEscalation("x")).toMatchObject({ ok: false, code: "not_found" });
  });
});
