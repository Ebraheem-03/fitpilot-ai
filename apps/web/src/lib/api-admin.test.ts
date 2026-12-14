import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { healthFixture } from "@/features/ops/fixture";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ getAccessToken: async () => "tok" }));

const {
  appointGymAdmin,
  assignTrainer,
  changeRole,
  createGym,
  getAuditPage,
  getGymAnalytics,
  getJoinCode,
  getMemberPage,
  getSystemHealth,
  listManagedGyms,
  rotateJoinCode,
  setMemberStatus,
  unassignTrainer,
} = await import("./api-admin");
const { AT, ESCALATION: ESC, GYM, MEMBER, TRAINER } = await import("@/lib/testing/gym-fixtures");

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("system health API client", () => {
  beforeEach(() => vi.stubEnv("API_BASE_URL", "http://api.test"));
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("calls the admin endpoint with the bearer token and parses the contract", async () => {
    const fetch = vi.fn(async () => reply(200, healthFixture()));
    vi.stubGlobal("fetch", fetch);
    const health = await getSystemHealth();
    expect(health?.tracking.sessions_completed).toBe(4);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api.test/api/v1/admin/system-health");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("returns null when the API hides the endpoint (not a platform admin)", async () => {
    vi.stubGlobal("fetch", async () => reply(404, { detail: "Not Found" }));
    expect(await getSystemHealth()).toBeNull();
  });

  it("throws on a server error or a body that breaks the contract", async () => {
    vi.stubGlobal("fetch", async () => reply(500, {}));
    await expect(getSystemHealth()).rejects.toThrow();
    vi.stubGlobal("fetch", async () => reply(200, { ...healthFixture(), user_id: "x" }));
    await expect(getSystemHealth()).rejects.toThrow();
  });
});

describe("gym admin API client", () => {
  beforeEach(() => vi.stubEnv("API_BASE_URL", "http://api.test"));
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });
  const BASE = "http://api.test/api/v1";
  const sent = (fetch: ReturnType<typeof vi.fn>, i = 0) => {
    const [url, init] = fetch.mock.calls[i] as unknown as [string, RequestInit];
    return {
      url,
      method: init.method ?? "GET",
      body: init.body ? JSON.parse(String(init.body)) : null,
    };
  };

  it("reads gyms, members, join code, analytics and audit pages; 404 is null", async () => {
    const { analytics, auditEvent, memberRow } = await import("@/lib/testing/gym-fixtures");
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith("/admin/gyms"))
        return reply(200, { gyms: [{ id: GYM, name: "Demo Gym", created_at: AT }] });
      if (url.includes("/members"))
        return reply(200, { members: [memberRow()], total: 1, limit: 200, offset: 0 });
      if (url.includes("/join-code")) return reply(200, { gym_id: GYM, join_code: "ABCDEFGHJK" });
      if (url.includes("/analytics")) return reply(200, analytics());
      return reply(200, { events: [auditEvent()], next_before: AT });
    });
    vi.stubGlobal("fetch", fetch);
    expect((await listManagedGyms())?.[0]?.name).toBe("Demo Gym");
    expect((await getMemberPage(GYM))?.total).toBe(1);
    expect((await getJoinCode(GYM))?.join_code).toBe("ABCDEFGHJK");
    expect((await getGymAnalytics(GYM))?.sessions_per_week).toHaveLength(8);
    expect((await getAuditPage(GYM, AT))?.next_before).toBe(AT);
    expect(fetch.mock.calls.map((c) => c[0])).toEqual([
      `${BASE}/admin/gyms`,
      `${BASE}/admin/gyms/${GYM}/members?limit=200&offset=0`,
      `${BASE}/admin/gyms/${GYM}/join-code`,
      `${BASE}/admin/analytics?gym_id=${GYM}`,
      `${BASE}/admin/gyms/${GYM}/audit-events?limit=50&before=${encodeURIComponent(AT)}`,
    ]);
    vi.stubGlobal("fetch", async () => reply(404, { detail: { code: "not_found" } }));
    expect(await listManagedGyms()).toBeNull();
    expect(await getMemberPage(GYM)).toBeNull();
    expect(await getGymAnalytics("nope")).toBeNull();
  });

  it("sends each change to its endpoint with the contract's body", async () => {
    const fetch = vi.fn(async (_url: string, init: RequestInit) => {
      if (init.method === "DELETE") return new Response(null, { status: 204 });
      if (String(_url).endsWith("/trainer"))
        return reply(200, {
          id: ESC,
          gym_id: GYM,
          trainer_id: TRAINER,
          member_id: MEMBER,
          created_at: AT,
          ended_at: null,
        });
      if (String(_url).includes("join-code"))
        return reply(200, { gym_id: GYM, join_code: "BCDEFGHJKM" });
      if (String(_url).endsWith("/admin/gyms"))
        return reply(201, { id: GYM, name: "New Gym", created_at: AT });
      return reply(200, {
        id: ESC,
        gym_id: GYM,
        user_id: MEMBER,
        role: "member",
        display_name: "Sam",
        status: "paused",
        sharing_consented_at: AT,
        joined_at: AT,
      });
    });
    vi.stubGlobal("fetch", fetch);
    expect((await setMemberStatus(GYM, MEMBER, "paused")).ok).toBe(true);
    expect((await assignTrainer(GYM, MEMBER, TRAINER)).ok).toBe(true);
    expect((await unassignTrainer(GYM, MEMBER)).ok).toBe(true);
    expect((await changeRole(GYM, MEMBER, "trainer")).ok).toBe(true);
    expect(await rotateJoinCode(GYM)).toMatchObject({
      ok: true,
      data: { join_code: "BCDEFGHJKM" },
    });
    expect((await createGym("New Gym")).ok).toBe(true);
    expect((await appointGymAdmin(GYM, MEMBER)).ok).toBe(true);
    const m = `${BASE}/admin/gyms/${GYM}/members/${MEMBER}`;
    expect(fetch.mock.calls.map((_, i) => sent(fetch, i))).toEqual([
      { url: m, method: "PATCH", body: { status: "paused" } },
      { url: `${m}/trainer`, method: "PUT", body: { trainer_id: TRAINER } },
      { url: `${m}/trainer`, method: "DELETE", body: null },
      { url: `${m}/role`, method: "POST", body: { role: "trainer" } },
      { url: `${BASE}/admin/gyms/${GYM}/join-code/rotate`, method: "POST", body: null },
      { url: `${BASE}/admin/gyms`, method: "POST", body: { name: "New Gym" } },
      { url: `${BASE}/admin/gyms/${GYM}/admins`, method: "POST", body: { user_id: MEMBER } },
    ]);
  });

  it("returns a rule's 409 code as data and refuses malformed ids without a call", async () => {
    const fetch = vi.fn(async () => reply(409, { detail: { code: "sharing_consent_missing" } }));
    vi.stubGlobal("fetch", fetch);
    expect(await assignTrainer(GYM, MEMBER, TRAINER)).toEqual({
      ok: false,
      status: 409,
      code: "sharing_consent_missing",
    });
    expect(await setMemberStatus(GYM, "x", "paused")).toMatchObject({ code: "not_found" });
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
