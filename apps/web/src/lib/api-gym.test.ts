import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GYM, memberEscalation, myGym } from "@/lib/testing/gym-fixtures";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ getAccessToken: async () => "tok" }));

const { askTrainer, getMyGym, joinGym, leaveGym, listMyEscalations } = await import("./api-gym");

const reply = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status });
const call = (fetch: ReturnType<typeof vi.fn>, i = 0) => {
  const [url, init] = fetch.mock.calls[i] as unknown as [string, RequestInit];
  return {
    url,
    method: init.method ?? "GET",
    body: init.body ? JSON.parse(String(init.body)) : null,
  };
};

describe("member gym API client", () => {
  beforeEach(() => vi.stubEnv("API_BASE_URL", "http://api.test"));
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("reads the caller's one membership, or null without a gym", async () => {
    vi.stubGlobal("fetch", async () => reply(200, { memberships: [myGym()] }));
    expect((await getMyGym())?.gym_name).toBe("Demo Gym");
    vi.stubGlobal("fetch", async () => reply(200, { memberships: [] }));
    expect(await getMyGym()).toBeNull();
  });

  it("joins with the code, the name and the explicit sharing consent", async () => {
    const fetch = vi.fn(async () => reply(201, myGym()));
    vi.stubGlobal("fetch", fetch);
    const request = {
      join_code: "ABCDEFGHJK",
      display_name: "Sam",
      sharing_consent: true as const,
    };
    expect(await joinGym(request)).toMatchObject({ ok: true, data: { gym_id: GYM } });
    expect(call(fetch)).toEqual({
      url: "http://api.test/api/v1/gyms/join",
      method: "POST",
      body: request,
    });
  });

  it("returns the API's refusal codes as data and throws on an outage", async () => {
    const request = {
      join_code: "ABCDEFGHJK",
      display_name: "Sam",
      sharing_consent: true as const,
    };
    vi.stubGlobal("fetch", async () => reply(404, { detail: { code: "gym_not_found" } }));
    expect(await joinGym(request)).toEqual({ ok: false, status: 404, code: "gym_not_found" });
    vi.stubGlobal("fetch", async () => reply(409, { detail: { code: "already_in_a_gym" } }));
    expect(await joinGym(request)).toMatchObject({ code: "already_in_a_gym" });
    vi.stubGlobal("fetch", async () => reply(422, { detail: [{ loc: ["body"] }] }));
    expect(await joinGym(request)).toMatchObject({ code: "invalid" });
    vi.stubGlobal("fetch", async () => reply(500, {}));
    await expect(joinGym(request)).rejects.toThrow();
  });

  it("leaves by gym id with DELETE and never calls the API with a malformed id", async () => {
    const fetch = vi.fn(async () => reply(204));
    vi.stubGlobal("fetch", fetch);
    expect(await leaveGym(GYM)).toEqual({ ok: true, data: null });
    expect(call(fetch)).toMatchObject({
      url: `http://api.test/api/v1/gyms/me/${GYM}`,
      method: "DELETE",
    });
    expect(await leaveGym("../admin")).toMatchObject({ ok: false, code: "not_found" });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("lists the member's requests with the trainer's resolution note", async () => {
    const resolved = memberEscalation({
      status: "resolved",
      resolution_code: "advice_given",
      resolution_note: "Lower the depth.",
      resolved_at: "2026-12-11T09:30:00+00:00",
    });
    vi.stubGlobal("fetch", async () => reply(200, [resolved]));
    expect((await listMyEscalations())[0]?.resolution_note).toBe("Lower the depth.");
  });

  it("asks the trainer and tells a new request from the open one returned again", async () => {
    const fetch = vi.fn(async () => reply(201, memberEscalation()));
    vi.stubGlobal("fetch", fetch);
    const request = { reason_code: "plan_too_hard" as const, note: null, gym_id: null };
    expect(await askTrainer(request)).toMatchObject({ ok: true, existing: false });
    expect(call(fetch)).toEqual({
      url: "http://api.test/api/v1/escalations",
      method: "POST",
      body: request,
    });
    vi.stubGlobal("fetch", async () => reply(200, memberEscalation()));
    expect(await askTrainer(request)).toMatchObject({ ok: true, existing: true });
    vi.stubGlobal("fetch", async () => reply(409, { detail: { code: "no_trainer" } }));
    expect(await askTrainer(request)).toMatchObject({ ok: false, code: "no_trainer" });
  });
});
