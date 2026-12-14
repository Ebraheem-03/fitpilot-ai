import { beforeEach, describe, expect, it, vi } from "vitest";
import { AT, GYM, MEMBER, TRAINER, auditEvent } from "@/lib/testing/gym-fixtures";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const api = {
  appointGymAdmin: vi.fn(),
  assignTrainer: vi.fn(),
  changeRole: vi.fn(),
  createGym: vi.fn(),
  getAuditPage: vi.fn(),
  rotateJoinCode: vi.fn(),
  setMemberStatus: vi.fn(),
  unassignTrainer: vi.fn(),
};
vi.mock("@/lib/api-admin", () => api);
vi.mock("@/lib/api-gym", () => ({ isUuid: (id: string) => /^[0-9a-f-]{36}$/.test(id) }));

const actions = await import("./actions");
const OK = { ok: true, data: null };

beforeEach(() => {
  for (const m of [...Object.values(api), revalidatePath]) m.mockReset();
});

describe("gym admin actions", () => {
  it("send each change to the API with checked values and refresh the admin page", async () => {
    for (const m of Object.values(api)) m.mockResolvedValue(OK);
    expect(
      await actions.setMemberStatusAction({ gymId: GYM, userId: MEMBER, status: "cancelled" }),
    ).toEqual({ ok: true });
    expect(api.setMemberStatus).toHaveBeenCalledWith(GYM, MEMBER, "cancelled");
    await actions.assignTrainerAction({ gymId: GYM, userId: MEMBER, trainerId: TRAINER });
    expect(api.assignTrainer).toHaveBeenCalledWith(GYM, MEMBER, TRAINER);
    await actions.unassignTrainerAction({ gymId: GYM, userId: MEMBER });
    expect(api.unassignTrainer).toHaveBeenCalledWith(GYM, MEMBER);
    await actions.changeRoleAction({ gymId: GYM, userId: MEMBER, role: "trainer" });
    expect(api.changeRole).toHaveBeenCalledWith(GYM, MEMBER, "trainer");
    expect(revalidatePath).toHaveBeenCalledWith("/app/admin");
  });

  it("refuse bad ids, unknown statuses and admin roles without calling the API", async () => {
    expect(
      await actions.setMemberStatusAction({ gymId: GYM, userId: MEMBER, status: "banned" }),
    ).toEqual({ ok: false, code: "invalid" });
    expect(
      await actions.changeRoleAction({ gymId: GYM, userId: MEMBER, role: "gym_admin" }),
    ).toEqual({ ok: false, code: "invalid" });
    expect(
      await actions.assignTrainerAction({ gymId: GYM, userId: MEMBER, trainerId: "x" }),
    ).toEqual({ ok: false, code: "invalid" });
    expect(await actions.rotateJoinCodeAction("x")).toEqual({ ok: false, code: "invalid" });
    for (const m of Object.values(api)) expect(m).not.toHaveBeenCalled();
  });

  it("pass rule codes through and map outages to unknown", async () => {
    api.assignTrainer.mockResolvedValue({
      ok: false,
      status: 409,
      code: "sharing_consent_missing",
    });
    expect(
      await actions.assignTrainerAction({ gymId: GYM, userId: MEMBER, trainerId: TRAINER }),
    ).toEqual({ ok: false, code: "sharing_consent_missing" });
    api.setMemberStatus.mockRejectedValue(new Error("API responded 500"));
    expect(
      await actions.setMemberStatusAction({ gymId: GYM, userId: MEMBER, status: "paused" }),
    ).toEqual({ ok: false, code: "unknown" });
    api.setMemberStatus.mockRejectedValue(new Error("REDIRECT /session-expired"));
    await expect(
      actions.setMemberStatusAction({ gymId: GYM, userId: MEMBER, status: "paused" }),
    ).rejects.toThrow("REDIRECT");
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("rotate returns the new code; load more pages by the cursor", async () => {
    api.rotateJoinCode.mockResolvedValue({
      ok: true,
      data: { gym_id: GYM, join_code: "BCDEFGHJKM" },
    });
    expect(await actions.rotateJoinCodeAction(GYM)).toEqual({ ok: true, joinCode: "BCDEFGHJKM" });
    const page = { events: [auditEvent()], next_before: null };
    api.getAuditPage.mockResolvedValue(page);
    expect(await actions.loadAuditPageAction({ gymId: GYM, before: AT })).toEqual({
      ok: true,
      page,
    });
    expect(api.getAuditPage).toHaveBeenCalledWith(GYM, AT);
    expect(await actions.loadAuditPageAction({ gymId: GYM, before: "yesterday" })).toEqual({
      ok: false,
      code: "invalid",
    });
  });

  it("platform admin: create a gym and appoint an admin by id", async () => {
    api.createGym.mockResolvedValue({ ok: true, data: { id: GYM, name: "North", created_at: AT } });
    const create = new FormData();
    create.set("name", "  North ");
    expect(await actions.createGymAction({ status: "idle" }, create)).toMatchObject({
      status: "created",
    });
    expect(api.createGym).toHaveBeenCalledWith("North");
    const empty = new FormData();
    empty.set("name", " ");
    expect(await actions.createGymAction({ status: "idle" }, empty)).toEqual({
      status: "error",
      code: "invalid",
    });

    api.appointGymAdmin.mockResolvedValue({ ok: false, status: 409, code: "already_in_a_gym" });
    const appoint = new FormData();
    appoint.set("gym_id", GYM);
    appoint.set("user_id", ` ${MEMBER} `);
    expect(await actions.appointGymAdminAction({ status: "idle" }, appoint)).toEqual({
      status: "error",
      code: "already_in_a_gym",
    });
    expect(api.appointGymAdmin).toHaveBeenCalledWith(GYM, MEMBER);
    appoint.set("user_id", "not-a-uuid");
    expect(await actions.appointGymAdminAction({ status: "idle" }, appoint)).toEqual({
      status: "error",
      code: "invalid",
    });
  });
});
