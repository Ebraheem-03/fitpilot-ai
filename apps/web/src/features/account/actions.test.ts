import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const deleteAccount = vi.fn<() => Promise<boolean>>();
vi.mock("@/lib/api-account", () => ({ deleteAccount }));

const { deleteAccountAction } = await import("./actions");

beforeEach(() => {
  deleteAccount.mockReset();
});

describe("deleteAccountAction", () => {
  it("refuses anything but the exact confirmation without calling the API", async () => {
    for (const bad of ["", "delete", "DELETE ", "yes"]) {
      expect(await deleteAccountAction(bad)).toEqual({ ok: false });
    }
    expect(deleteAccount).not.toHaveBeenCalled();
  });

  it("reports what the API did", async () => {
    deleteAccount.mockResolvedValueOnce(true).mockResolvedValueOnce(false);
    expect(await deleteAccountAction("DELETE")).toEqual({ ok: true });
    expect(await deleteAccountAction("DELETE")).toEqual({ ok: false });
  });

  it("turns errors into a failure but lets a session redirect through", async () => {
    deleteAccount.mockRejectedValueOnce(new Error("API responded 500"));
    expect(await deleteAccountAction("DELETE")).toEqual({ ok: false });
    deleteAccount.mockRejectedValueOnce(new Error("REDIRECT /session-expired"));
    await expect(deleteAccountAction("DELETE")).rejects.toThrow("REDIRECT");
  });
});
