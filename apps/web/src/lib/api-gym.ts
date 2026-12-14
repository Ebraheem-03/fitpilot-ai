import "server-only";
import {
  MemberEscalationView,
  MyGymMembership,
  MyGymMemberships,
  type GymJoinRequest,
  type MemberEscalationRequest,
} from "@fitpilot/exercise-contracts";
import { apiFetch, json } from "@/lib/api";
import { type Outcome, outcome } from "@/lib/api-outcome";

/** The member's side of a gym (FR-11, ADR-0016 §1, §5). Every response is parsed with the zod
 * contract. Scope refusals are 404 by design; they come back as data, never as a crash. */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isUuid = (id: string) => UUID.test(id);

/** The caller's gym membership (one gym per user in M5), or null without one. */
export async function getMyGym(): Promise<MyGymMembership | null> {
  const page = MyGymMemberships.parse(await json<unknown>(await apiFetch("/gyms/me")));
  return page.memberships[0] ?? null;
}

/** 201 joined, 200 already a member. 404 `gym_not_found`, 409 `already_in_a_gym`, 422. */
export async function joinGym(request: GymJoinRequest): Promise<Outcome<MyGymMembership>> {
  const res = await apiFetch("/gyms/join", { method: "POST", body: JSON.stringify(request) });
  return outcome(res, (body) => MyGymMembership.parse(body));
}

/** Leave: the membership is deleted and trainer access ends at once. */
export async function leaveGym(gymId: string): Promise<Outcome<null>> {
  if (!isUuid(gymId)) return { ok: false, status: 404, code: "not_found" };
  const res = await apiFetch(`/gyms/me/${gymId}`, { method: "DELETE" });
  return outcome(res, () => null);
}

const EscalationList = MemberEscalationView.array();

/** The member's own requests, newest first, with the trainer's resolution note. */
export async function listMyEscalations(): Promise<MemberEscalationView[]> {
  return EscalationList.parse(await json<unknown>(await apiFetch("/escalations/me")));
}

/** "Ask my trainer". 201 new; 200 the open request again (`existing`); 409 `no_trainer`. */
export async function askTrainer(
  request: MemberEscalationRequest,
): Promise<
  | { ok: true; data: MemberEscalationView; existing: boolean }
  | { ok: false; status: number; code: string }
> {
  const res = await apiFetch("/escalations", { method: "POST", body: JSON.stringify(request) });
  const result = await outcome(res, (body) => MemberEscalationView.parse(body));
  return result.ok ? { ...result, existing: res.status === 200 } : result;
}
