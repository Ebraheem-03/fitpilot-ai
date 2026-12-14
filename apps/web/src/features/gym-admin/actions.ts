"use server";

import {
  AssignableRole,
  GymAdminAppointRequest,
  GymCreateRequest,
  MembershipStatus,
} from "@fitpilot/exercise-contracts";
import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import {
  appointGymAdmin,
  assignTrainer,
  changeRole,
  createGym,
  getAuditPage,
  rotateJoinCode,
  setMemberStatus,
  unassignTrainer,
} from "@/lib/api-admin";
import { isUuid } from "@/lib/api-gym";
import type {
  AdminResult,
  AppointState,
  AuditPageResult,
  CreateGymState,
  RotateResult,
} from "./state";

const PAGE = "/app/admin";
const TIMESTAMP = /^\d{4}-\d{2}-\d{2}T[\d:.]+(Z|[+-]\d{2}:\d{2})$/;

async function run(fn: () => Promise<{ ok: boolean; code?: string }>): Promise<AdminResult> {
  try {
    const result = await fn();
    if (!result.ok) return { ok: false, code: result.code ?? "unknown" };
    revalidatePath(PAGE);
    return { ok: true };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return { ok: false, code: "unknown" };
  }
}

const ids = (...values: string[]) => values.every((v) => isUuid(String(v)));
const BAD = { ok: false, code: "invalid" } as const;

/** Every gym-admin change is checked again by the API (ADR-0016 §2) and audited there. */
export async function setMemberStatusAction(input: {
  gymId: string;
  userId: string;
  status: string;
}): Promise<AdminResult> {
  const status = MembershipStatus.safeParse(input.status);
  if (!ids(input.gymId, input.userId) || !status.success) return BAD;
  return run(() => setMemberStatus(input.gymId, input.userId, status.data));
}

export async function assignTrainerAction(input: {
  gymId: string;
  userId: string;
  trainerId: string;
}): Promise<AdminResult> {
  if (!ids(input.gymId, input.userId, input.trainerId)) return BAD;
  return run(() => assignTrainer(input.gymId, input.userId, input.trainerId));
}

export async function unassignTrainerAction(input: {
  gymId: string;
  userId: string;
}): Promise<AdminResult> {
  if (!ids(input.gymId, input.userId)) return BAD;
  return run(() => unassignTrainer(input.gymId, input.userId));
}

export async function changeRoleAction(input: {
  gymId: string;
  userId: string;
  role: string;
}): Promise<AdminResult> {
  const role = AssignableRole.safeParse(input.role);
  if (!ids(input.gymId, input.userId) || !role.success) return BAD;
  return run(() => changeRole(input.gymId, input.userId, role.data));
}

/** The old code stops working at once; the new one is returned to show. */
export async function rotateJoinCodeAction(gymId: string): Promise<RotateResult> {
  if (!ids(gymId)) return BAD;
  try {
    const result = await rotateJoinCode(gymId);
    if (!result.ok) return { ok: false, code: result.code };
    revalidatePath(PAGE);
    return { ok: true, joinCode: result.data.join_code };
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false, code: "unknown" };
  }
}

/** An older page of the audit trail ("Load more"). */
export async function loadAuditPageAction(input: {
  gymId: string;
  before: string;
}): Promise<AuditPageResult> {
  if (!ids(input.gymId) || !TIMESTAMP.test(String(input.before))) return BAD;
  try {
    const page = await getAuditPage(input.gymId, input.before);
    return page ? { ok: true, page } : { ok: false, code: "not_found" };
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false, code: "unknown" };
  }
}

/** Platform admin: create a gym. */
export async function createGymAction(
  _prev: CreateGymState,
  form: FormData,
): Promise<CreateGymState> {
  const parsed = GymCreateRequest.safeParse({ name: form.get("name") });
  if (!parsed.success) return { status: "error", code: "invalid" };
  try {
    const result = await createGym(parsed.data.name);
    if (!result.ok) return { status: "error", code: result.code };
    revalidatePath(PAGE);
    return { status: "created", gym: result.data };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown" };
  }
}

/** Platform admin: appoint a gym admin by user id. */
export async function appointGymAdminAction(
  _prev: AppointState,
  form: FormData,
): Promise<AppointState> {
  const gymId = String(form.get("gym_id") ?? "");
  const parsed = GymAdminAppointRequest.safeParse({
    user_id: String(form.get("user_id") ?? "").trim(),
  });
  if (!isUuid(gymId) || !parsed.success) return { status: "error", code: "invalid" };
  try {
    const result = await appointGymAdmin(gymId, parsed.data.user_id);
    if (!result.ok) return { status: "error", code: result.code };
    revalidatePath(PAGE);
    return { status: "appointed" };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown" };
  }
}
