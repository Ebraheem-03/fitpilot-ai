import "server-only";
import {
  EscalationView,
  PlanValidationIssue,
  TrainerMemberDetail,
  TrainerMemberSummary,
  TrainingPlanResource,
  type EscalationResolveRequest,
  type EscalationStatus,
  type TrainerEscalationRequest,
  type TrainerPlanModificationRequest,
} from "@fitpilot/exercise-contracts";
import { ApiError, apiFetch, json } from "@/lib/api";
import { isUuid } from "@/lib/api-gym";
import { type Outcome, outcome } from "@/lib/api-outcome";

/**
 * The trainer's calls (FR-11, FR-10, FR-02; ADR-0016 §3–§5). The API answers 404 to anyone but an
 * active trainer with an active assignment, so a read that 404s is `null` (the page says "not
 * found") and a refused change is data. Every response is parsed with the shared zod contract.
 */

const Members = TrainerMemberSummary.array();
const Escalations = EscalationView.array();

/** The caller's assigned members, or null when the API says this isn't a trainer. */
export async function listTrainerMembers(): Promise<TrainerMemberSummary[] | null> {
  const res = await apiFetch("/trainer/members");
  if (res.status === 404) return null;
  return Members.parse(await json<unknown>(res));
}

/** Plan, versions, workout summaries and progress of one assigned member; null when not theirs. */
export async function getTrainerMember(memberId: string): Promise<TrainerMemberDetail | null> {
  if (!isUuid(memberId)) return null;
  const res = await apiFetch(`/trainer/members/${memberId}`);
  if (res.status === 404) return null;
  return TrainerMemberDetail.parse(await json<unknown>(res));
}

export type TrainerChangeCode =
  | "invalid"
  | "not_found"
  | "plan_not_found"
  | "profile_required"
  | "idempotency_key_reused"
  | "modification_limit_reached";

export type TrainerChangeOutcome =
  | { ok: true; plan: TrainingPlanResource; replayed: boolean }
  | {
      ok: false;
      code: TrainerChangeCode;
      issues: PlanValidationIssue[];
      retryAfterS: number | null;
    };

const CHANGE_CODES: Record<string, TrainerChangeCode> = {
  plan_change_invalid: "invalid",
  not_found: "not_found",
  plan_not_found: "plan_not_found",
  profile_required: "profile_required",
  idempotency_key_reused: "idempotency_key_reused",
  modification_limit_reached: "modification_limit_reached",
};

/**
 * Change the member's plan: applied at once as a new version (`source: trainer`) with the reason,
 * which the member sees. One Idempotency-Key per intent; a retry replays (200). Refusals come back
 * with the validator's issues; nothing is saved then.
 */
export async function changeMemberPlan(
  memberId: string,
  idempotencyKey: string,
  request: TrainerPlanModificationRequest,
): Promise<TrainerChangeOutcome> {
  if (!isUuid(memberId)) return { ok: false, code: "not_found", issues: [], retryAfterS: null };
  const res = await apiFetch(`/trainer/members/${memberId}/plan-modifications`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(request),
  });
  if (res.ok) {
    return {
      ok: true,
      plan: TrainingPlanResource.parse(await res.json()),
      replayed: res.headers.get("Idempotent-Replayed") === "true",
    };
  }
  const body = (await res.json().catch(() => null)) as {
    detail?: { code?: string; issues?: unknown };
  } | null;
  const code = CHANGE_CODES[body?.detail?.code ?? ""];
  if (!code) throw new ApiError(res.status, body);
  const issues = PlanValidationIssue.array().safeParse(body?.detail?.issues ?? []);
  const retry = Number(res.headers.get("Retry-After"));
  return {
    ok: false,
    code,
    issues: issues.success ? issues.data : [],
    retryAfterS: Number.isFinite(retry) && retry > 0 ? Math.ceil(retry) : null,
  };
}

/** The assigned members' escalations, open and acknowledged, newest first; null when this isn't a trainer. */
export async function listTrainerEscalations(
  status: EscalationStatus | null = null,
): Promise<EscalationView[] | null> {
  const res = await apiFetch(`/trainer/escalations${status ? `?status=${status}` : ""}`);
  if (res.status === 404) return null;
  return Escalations.parse(await json<unknown>(res));
}

const NOT_FOUND = { ok: false, status: 404, code: "not_found" } as const;

export async function acknowledgeEscalation(id: string): Promise<Outcome<EscalationView>> {
  if (!isUuid(id)) return NOT_FOUND;
  const res = await apiFetch(`/trainer/escalations/${id}/acknowledge`, { method: "POST" });
  return outcome(res, (b) => EscalationView.parse(b));
}

export async function resolveEscalation(
  id: string,
  request: EscalationResolveRequest,
): Promise<Outcome<EscalationView>> {
  if (!isUuid(id)) return NOT_FOUND;
  const res = await apiFetch(`/trainer/escalations/${id}/resolve`, {
    method: "POST",
    body: JSON.stringify(request),
  });
  return outcome(res, (b) => EscalationView.parse(b));
}

export async function raiseEscalation(
  request: TrainerEscalationRequest,
): Promise<Outcome<EscalationView>> {
  const res = await apiFetch("/trainer/escalations", {
    method: "POST",
    body: JSON.stringify(request),
  });
  return outcome(res, (b) => EscalationView.parse(b));
}
