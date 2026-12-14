import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { healthFixture } from "@/features/ops/fixture";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ getAccessToken: async () => "tok" }));

const { getSystemHealth } = await import("./api-admin");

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
