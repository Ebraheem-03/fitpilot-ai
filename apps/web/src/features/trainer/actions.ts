"use server";

import {
  EscalationResolveRequest,
  TrainerEscalationRequest,
  TrainerPlanModificationRequest,
} from "@fitpilot/exercise-contracts";
import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import { isUuid } from "@/lib/api-gym";
import {
  acknowledgeEscalation,
  changeMemberPlan,
  raiseEscalation,
  resolveEscalation,
} from "@/lib/api-trainer";
import type { QueueResult, RaiseState, TrainerChangeState } from "./state";

const KEY = /^[A-Za-z0-9_.:-]{8,128}$/;
const BAD_INPUT: TrainerChangeState = {
  status: "error",
  code: "bad_input",
  issues: [],
  retryAfterS: null,
};
const UNKNOWN: TrainerChangeState = { ...BAD_INPUT, code: "unknown" };

const text = (value: FormDataEntryValue | null): string | null => {
  const trimmed = String(value ?? "").trim();
  return trimmed === "" ? null : trimmed;
};
function whole(value: FormDataEntryValue | null): number | null {
  if (value === null || String(value).trim() === "") return null;
  return Number(value);
}

function refresh(memberId?: string) {
  revalidatePath("/app/trainer");
  if (memberId) revalidatePath(`/app/trainer/members/${memberId}`);
}

/**
 * The trainer changes an assigned member's plan (FR-11, ADR-0016 §4): applied at once as a new
 * version with the reason, which the member sees. The browser makes one Idempotency-Key per intent;
 * a retry replays. Refusals come back with the validator's issues; nothing is saved then.
 */
export async function changeMemberPlanAction(
  _prev: TrainerChangeState,
  form: FormData,
): Promise<TrainerChangeState> {
  const memberId = String(form.get("member_id") ?? "");
  const key = String(form.get("idempotency_key") ?? "");
  if (!isUuid(memberId) || !KEY.test(key)) return UNKNOWN;
  const [day, exerciseId] = String(form.get("target") ?? "").split("|");
  const swap = form.get("kind") === "swap";
  const parsed = TrainerPlanModificationRequest.safeParse({
    edits: [
      {
        kind: swap ? "swap" : "adjust",
        day_of_week: day,
        exercise_id: exerciseId,
        new_exercise_id: swap ? text(form.get("new_exercise_id")) : null,
        sets: swap ? null : whole(form.get("sets")),
        reps: swap ? null : whole(form.get("reps")),
        duration_s: swap ? null : whole(form.get("duration_s")),
        rest_s: swap ? null : whole(form.get("rest_s")),
      },
    ],
    reason: String(form.get("reason") ?? ""),
  });
  if (!parsed.success) return BAD_INPUT;
  try {
    const result = await changeMemberPlan(memberId, key, parsed.data);
    if (!result.ok) {
      return {
        status: "error",
        code: result.code,
        issues: result.issues,
        retryAfterS: result.retryAfterS,
      };
    }
    refresh(memberId);
    return { status: "changed", version: result.plan.version, replayed: result.replayed };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return UNKNOWN;
  }
}

async function run(fn: () => Promise<{ ok: boolean; code?: string }>): Promise<QueueResult> {
  try {
    const result = await fn();
    if (!result.ok) return { ok: false, code: result.code ?? "unknown" };
    refresh();
    return { ok: true };
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false, code: "unknown" };
  }
}

export async function acknowledgeAction(escalationId: string): Promise<QueueResult> {
  if (!isUuid(String(escalationId))) return { ok: false, code: "not_found" };
  return run(() => acknowledgeEscalation(escalationId));
}

/** Resolve with a fixed code and an optional note, which the member sees (never logged). */
export async function resolveAction(input: {
  escalationId: string;
  resolutionCode: string;
  note: string;
}): Promise<QueueResult> {
  if (!isUuid(String(input.escalationId))) return { ok: false, code: "not_found" };
  const parsed = EscalationResolveRequest.safeParse({
    resolution_code: input.resolutionCode,
    note: text(input.note),
  });
  if (!parsed.success) return { ok: false, code: "invalid" };
  return run(() => resolveEscalation(input.escalationId, parsed.data));
}

/** Raise an escalation for one of the trainer's members. */
export async function raiseEscalationAction(
  _prev: RaiseState,
  form: FormData,
): Promise<RaiseState> {
  const parsed = TrainerEscalationRequest.safeParse({
    member_id: form.get("member_id"),
    reason_code: form.get("reason_code"),
    note: text(form.get("note")),
  });
  if (!parsed.success) return { status: "error", code: "invalid" };
  try {
    const result = await raiseEscalation(parsed.data);
    if (!result.ok) return { status: "error", code: result.code };
    refresh(parsed.data.member_id);
    return { status: "raised" };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown" };
  }
}
