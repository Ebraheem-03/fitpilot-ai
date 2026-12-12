import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ProposeAdjustmentsOutcome } from "@/lib/api-progress";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const proposeAdjustments = vi.fn<() => Promise<ProposeAdjustmentsOutcome>>();
vi.mock("@/lib/api-progress", () => ({ proposeAdjustments }));

const { proposeAdjustmentsAction } = await import("./actions");
const IDLE = { status: "idle" } as const;

beforeEach(() => {
  proposeAdjustments.mockReset();
  revalidatePath.mockClear();
});

describe("proposeAdjustmentsAction", () => {
  it("reports a stored proposal and refreshes the progress and plan pages", async () => {
    proposeAdjustments.mockResolvedValue({
      ok: true,
      plan: { id: "p1", status: "proposed" } as never,
      replayed: false,
    });
    expect(await proposeAdjustmentsAction(IDLE)).toEqual({
      status: "proposed",
      planId: "p1",
      replayed: false,
    });
    expect(revalidatePath).toHaveBeenCalledWith("/app/progress");
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan", "layout");
  });

  it("passes the API's refusal through as a message code, without refreshing", async () => {
    proposeAdjustments.mockResolvedValue({ ok: false, code: "proposal_pending" });
    expect(await proposeAdjustmentsAction(IDLE)).toEqual({
      status: "error",
      code: "proposal_pending",
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("turns an unexpected failure into a generic error", async () => {
    proposeAdjustments.mockRejectedValue(new Error("boom"));
    expect(await proposeAdjustmentsAction(IDLE)).toEqual({ status: "error", code: "unknown" });
  });

  it("lets a redirect to the session-expired page through", async () => {
    proposeAdjustments.mockRejectedValue(new Error("REDIRECT /session-expired"));
    await expect(proposeAdjustmentsAction(IDLE)).rejects.toThrow("REDIRECT");
  });
});
