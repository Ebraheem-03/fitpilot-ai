import "server-only";
import {
  AdminAuditEventPage,
  AdminMemberPage,
  GYM_ADMIN_LIMITS,
  GymAnalytics,
  GymMembershipView,
  GymSummary,
  GymSummaryList,
  JoinCodeView,
  SystemHealth,
  TrainerAssignmentView,
  type AssignableRole,
  type MembershipStatus,
} from "@fitpilot/exercise-contracts";
import { apiFetch, json } from "@/lib/api";
import { isUuid } from "@/lib/api-gym";
import { type Outcome, type Refusal, outcome } from "@/lib/api-outcome";

/**
 * Platform-admin system health (FR-13). Null when the API says 404: anyone but a platform admin
 * gets the same answer as an unknown route (ADR-0016 §2). Any other failure throws, so the app's
 * error boundary shows it rather than an empty report. Parsed with the shared zod contract.
 */
export async function getSystemHealth(): Promise<SystemHealth | null> {
  const res = await apiFetch("/admin/system-health");
  if (res.status === 404) return null;
  return SystemHealth.parse(await json<unknown>(res));
}

// --- Gym admin and platform admin (FR-11, ADR-0016 §2, §6) ---------------------------------------

/** The gyms the caller manages (a platform admin: every gym), or null when the API hides it. */
export async function listManagedGyms(): Promise<GymSummary[] | null> {
  const res = await apiFetch("/admin/gyms");
  if (res.status === 404) return null;
  return GymSummaryList.parse(await json<unknown>(res)).gyms;
}

async function readOrNull<T>(path: string, parse: (body: unknown) => T): Promise<T | null> {
  const res = await apiFetch(path);
  if (res.status === 404) return null;
  return parse(await json<unknown>(res));
}

const gymPath = (gymId: string) => `/admin/gyms/${gymId}`;

/** One page of the gym's members (membership facts and engagement counts only). */
export async function getMemberPage(
  gymId: string,
  limit: number = GYM_ADMIN_LIMITS.memberPage.max,
  offset = 0,
): Promise<AdminMemberPage | null> {
  if (!isUuid(gymId)) return null;
  return readOrNull(`${gymPath(gymId)}/members?limit=${limit}&offset=${offset}`, (b) =>
    AdminMemberPage.parse(b),
  );
}

export async function getJoinCode(gymId: string): Promise<JoinCodeView | null> {
  if (!isUuid(gymId)) return null;
  return readOrNull(`${gymPath(gymId)}/join-code`, (b) => JoinCodeView.parse(b));
}

export async function getGymAnalytics(gymId: string): Promise<GymAnalytics | null> {
  if (!isUuid(gymId)) return null;
  return readOrNull(`/admin/analytics?gym_id=${gymId}`, (b) => GymAnalytics.parse(b));
}

/** Newest first; pass the previous page's `next_before` for older events. */
export async function getAuditPage(
  gymId: string,
  before: string | null = null,
  limit: number = GYM_ADMIN_LIMITS.auditPage.default,
): Promise<AdminAuditEventPage | null> {
  if (!isUuid(gymId)) return null;
  const query = new URLSearchParams({ limit: String(limit) });
  if (before) query.set("before", before);
  return readOrNull(`${gymPath(gymId)}/audit-events?${query}`, (b) =>
    AdminAuditEventPage.parse(b),
  );
}

const NOT_FOUND: Refusal = { ok: false, status: 404, code: "not_found" };
const send = (path: string, method: string, body?: unknown) =>
  apiFetch(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export async function setMemberStatus(
  gymId: string,
  userId: string,
  status: MembershipStatus,
): Promise<Outcome<GymMembershipView>> {
  if (!isUuid(gymId) || !isUuid(userId)) return NOT_FOUND;
  const res = await send(`${gymPath(gymId)}/members/${userId}`, "PATCH", { status });
  return outcome(res, (b) => GymMembershipView.parse(b));
}

export async function assignTrainer(
  gymId: string,
  userId: string,
  trainerId: string,
): Promise<Outcome<TrainerAssignmentView>> {
  if (!isUuid(gymId) || !isUuid(userId) || !isUuid(trainerId)) return NOT_FOUND;
  const res = await send(`${gymPath(gymId)}/members/${userId}/trainer`, "PUT", {
    trainer_id: trainerId,
  });
  return outcome(res, (b) => TrainerAssignmentView.parse(b));
}

export async function unassignTrainer(gymId: string, userId: string): Promise<Outcome<null>> {
  if (!isUuid(gymId) || !isUuid(userId)) return NOT_FOUND;
  return outcome(await send(`${gymPath(gymId)}/members/${userId}/trainer`, "DELETE"), () => null);
}

export async function changeRole(
  gymId: string,
  userId: string,
  role: AssignableRole,
): Promise<Outcome<GymMembershipView>> {
  if (!isUuid(gymId) || !isUuid(userId)) return NOT_FOUND;
  const res = await send(`${gymPath(gymId)}/members/${userId}/role`, "POST", { role });
  return outcome(res, (b) => GymMembershipView.parse(b));
}

export async function rotateJoinCode(gymId: string): Promise<Outcome<JoinCodeView>> {
  if (!isUuid(gymId)) return NOT_FOUND;
  const res = await send(`${gymPath(gymId)}/join-code/rotate`, "POST");
  return outcome(res, (b) => JoinCodeView.parse(b));
}

/** Platform admin: create a gym. */
export async function createGym(name: string): Promise<Outcome<GymSummary>> {
  return outcome(await send("/admin/gyms", "POST", { name }), (b) => GymSummary.parse(b));
}

/** Platform admin: make a user (by id) the gym's admin. */
export async function appointGymAdmin(
  gymId: string,
  userId: string,
): Promise<Outcome<GymMembershipView>> {
  if (!isUuid(gymId) || !isUuid(userId)) return NOT_FOUND;
  const res = await send(`${gymPath(gymId)}/admins`, "POST", { user_id: userId });
  return outcome(res, (b) => GymMembershipView.parse(b));
}
