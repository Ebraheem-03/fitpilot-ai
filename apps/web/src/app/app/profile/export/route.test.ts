import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
const connection = vi.fn(async () => undefined);
vi.mock("next/server", () => ({ connection: () => connection() }));
const exportAccount = vi.fn();
vi.mock("@/lib/api-account", () => ({ exportAccount: () => exportAccount() }));

const { GET } = await import("./route");

describe("GET /app/profile/export", () => {
  it("returns the member's export as a dated, uncached JSON download", async () => {
    const doc = { format_version: 1, exported_at: "2026-12-14T10:00:00+00:00", account: {} };
    exportAccount.mockResolvedValue(doc);
    const res = await GET();
    expect(res.headers.get("content-type")).toMatch(/^application\/json/);
    expect(res.headers.get("content-disposition")).toBe(
      'attachment; filename="fitpilot-data-2026-12-14.json"',
    );
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(JSON.parse(await res.text())).toEqual(doc);
    expect(connection).toHaveBeenCalled(); // rendered per request, never at build time
  });
});
