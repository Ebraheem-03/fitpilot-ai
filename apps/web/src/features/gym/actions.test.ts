import { beforeEach, describe, expect, it, vi } from "vitest";
import { GYM, memberEscalation, myGym } from "@/lib/testing/gym-fixtures";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const joinGym = vi.fn();
const leaveGym = vi.fn();
const askTrainer = vi.fn();
vi.mock("@/lib/api-gym", () => ({
  joinGym,
  leaveGym,
  askTrainer,
  isUuid: (id: string) => /^[0-9a-f-]{36}$/.test(id),
}));

const { askTrainerAction, joinGymAction, leaveGymAction } = await import("./actions");
const form = (fields: Record<string, string>) => {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
};

beforeEach(() => {
  for (const m of [joinGym, leaveGym, askTrainer, revalidatePath]) m.mockReset();
});

describe("joinGymAction", () => {
  it("never calls the API without the ticked consent", async () => {
    const state = await joinGymAction(
      { status: "idle" },
      form({ join_code: "ABCDEFGHJK", display_name: "Sam" }),
    );
    expect(state).toEqual({ status: "error", code: "consent_required" });
    expect(joinGym).not.toHaveBeenCalled();
  });

  it("upper-cases the code, sends sharing_consent: true and refreshes the gym pages", async () => {
    joinGym.mockResolvedValue({ ok: true, data: myGym() });
    const state = await joinGymAction(
      { status: "idle" },
      form({ join_code: " abcdefghjk ", display_name: " Sam ", sharing_consent: "on" }),
    );
    expect(joinGym).toHaveBeenCalledWith({
      join_code: "ABCDEFGHJK",
      display_name: "Sam",
      sharing_consent: true,
    });
    expect(state).toEqual({ status: "joined", gymName: "Demo Gym" });
    expect(revalidatePath).toHaveBeenCalledWith("/app/gym");
  });

  it("refuses a malformed code locally and passes API refusals and outages through as codes", async () => {
    expect(
      await joinGymAction(
        { status: "idle" },
        form({ join_code: "O0O0", display_name: "Sam", sharing_consent: "on" }),
      ),
    ).toEqual({ status: "error", code: "invalid" });
    expect(joinGym).not.toHaveBeenCalled();
    const ok = form({ join_code: "ABCDEFGHJK", display_name: "Sam", sharing_consent: "on" });
    joinGym.mockResolvedValue({ ok: false, status: 409, code: "already_in_a_gym" });
    expect(await joinGymAction({ status: "idle" }, ok)).toEqual({
      status: "error",
      code: "already_in_a_gym",
    });
    joinGym.mockRejectedValue(new Error("API responded 500"));
    expect(await joinGymAction({ status: "idle" }, ok)).toEqual({
      status: "error",
      code: "unknown",
    });
    joinGym.mockRejectedValue(new Error("REDIRECT /session-expired"));
    await expect(joinGymAction({ status: "idle" }, ok)).rejects.toThrow("REDIRECT");
  });
});

describe("leaveGymAction", () => {
  it("leaves by gym id and refreshes; a bad id never reaches the API", async () => {
    leaveGym.mockResolvedValue({ ok: true, data: null });
    expect(await leaveGymAction(GYM)).toEqual({ ok: true });
    expect(leaveGym).toHaveBeenCalledWith(GYM);
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan");
    expect(await leaveGymAction("nope")).toEqual({ ok: false, code: "not_found" });
    expect(leaveGym).toHaveBeenCalledTimes(1);
  });
});

describe("askTrainerAction", () => {
  it("sends a fixed reason, the trimmed note and the gym", async () => {
    askTrainer.mockResolvedValue({ ok: true, data: memberEscalation(), existing: true });
    const state = await askTrainerAction(
      { status: "idle" },
      form({ reason_code: "plan_too_hard", note: "  Too long  ", gym_id: GYM }),
    );
    expect(askTrainer).toHaveBeenCalledWith({
      reason_code: "plan_too_hard",
      note: "Too long",
      gym_id: GYM,
    });
    expect(state).toMatchObject({ status: "sent", existing: true });
  });

  it("refuses free-text reasons and over-long notes without calling the API", async () => {
    for (const fields of [
      { reason_code: "my knee hurts", note: "" },
      { reason_code: "other", note: "x".repeat(281) },
    ]) {
      expect(await askTrainerAction({ status: "idle" }, form(fields))).toEqual({
        status: "error",
        code: "invalid",
      });
    }
    expect(askTrainer).not.toHaveBeenCalled();
  });

  it("passes no_trainer through", async () => {
    askTrainer.mockResolvedValue({ ok: false, status: 409, code: "no_trainer" });
    expect(await askTrainerAction({ status: "idle" }, form({ reason_code: "other" }))).toEqual({
      status: "error",
      code: "no_trainer",
    });
  });
});
