"use server";

import { PlanModificationRequest } from "@fitpilot/exercise-contracts";
import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import {
  decideProposal,
  generatePlan as apiGeneratePlan,
  isPlanId,
  modifyPlan,
} from "@/lib/api-plans";
import type { ChangeState, DecisionState } from "./change-state";
import type { GenerateState } from "./generate-state";

const KEY = /^[A-Za-z0-9_.:-]{8,128}$/;

/**
 * Generate (or regenerate) the member's plan. The browser makes one idempotency key per intent
 * (`GenerateButton`) and sends it as `idempotency_key`; a retry of the same click replays the
 * stored plan instead of generating a second one. The server never invents a plan on failure.
 */
export async function generatePlanAction(
  _prev: GenerateState,
  form: FormData,
): Promise<GenerateState> {
  const key = String(form.get("idempotency_key") ?? "");
  if (!KEY.test(key)) return { status: "error", code: "unknown", retryAfterS: null };

  try {
    const outcome = await apiGeneratePlan(key);
    if (!outcome.ok) {
      return { status: "error", code: outcome.code, retryAfterS: outcome.retryAfterS };
    }
    revalidatePath("/app/plan");
    const { plan } = outcome;
    return {
      status: "done",
      planStatus: plan.status === "needs_review" ? "needs_review" : "active",
      planId: plan.id,
      version: plan.version,
      replayed: outcome.replayed,
    };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return { status: "error", code: "unknown", retryAfterS: null };
  }
}

const BAD_INPUT: ChangeState = {
  status: "error",
  code: "bad_input",
  issues: [],
  retryAfterS: null,
};
const UNKNOWN: ChangeState = { status: "error", code: "unknown", issues: [], retryAfterS: null };

/** "" and missing are "leave as it is" (null); anything else must be a whole number. */
function whole(value: FormDataEntryValue | null): number | null {
  if (value === null || String(value).trim() === "") return null;
  return Number(value);
}
const text = (value: FormDataEntryValue | null): string | null => {
  const trimmed = String(value ?? "").trim();
  return trimmed === "" ? null : trimmed;
};

/**
 * "Change this exercise": store the member's edit as a PROPOSAL (`apply: false`). Nothing about
 * their plan changes until they accept it (`decideProposalAction`). The browser makes one
 * idempotency key per intent; a retry of the same click replays the stored proposal. The server
 * validates; whatever it refuses comes back as the validator's own issues, never fixed quietly.
 */
export async function proposeChangeAction(
  _prev: ChangeState,
  form: FormData,
): Promise<ChangeState> {
  const key = String(form.get("idempotency_key") ?? "");
  if (!KEY.test(key)) return UNKNOWN;
  const swap = form.get("kind") === "swap";
  const parsed = PlanModificationRequest.safeParse({
    edits: [
      {
        kind: swap ? "swap" : "adjust",
        day_of_week: form.get("day_of_week"),
        exercise_id: form.get("exercise_id"),
        new_exercise_id: swap ? text(form.get("new_exercise_id")) : null,
        // a swap keeps the old prescription (the server carries it over); an adjustment sends it
        sets: swap ? null : whole(form.get("sets")),
        reps: swap ? null : whole(form.get("reps")),
        duration_s: swap ? null : whole(form.get("duration_s")),
        rest_s: swap ? null : whole(form.get("rest_s")),
      },
    ],
    reason: text(form.get("reason")),
    apply: false,
  });
  if (!parsed.success) return BAD_INPUT;

  try {
    const outcome = await modifyPlan(key, parsed.data);
    if (!outcome.ok) {
      const { ok: _ok, ...failure } = outcome;
      void _ok;
      return { status: "error", ...failure };
    }
    revalidatePath("/app/plan", "layout");
    return {
      status: "proposed",
      planId: outcome.plan.id,
      version: outcome.plan.version,
      replayed: outcome.replayed,
    };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return UNKNOWN;
  }
}

/**
 * Accept or decline a pending proposal: the member's own decision, from the buttons. Accepting
 * makes it their plan (the API validates it again against their profile as it is now).
 */
export async function decideProposalAction(
  _prev: DecisionState,
  form: FormData,
): Promise<DecisionState> {
  const planId = String(form.get("plan_id") ?? "");
  const decision = form.get("decision");
  if (!isPlanId(planId) || (decision !== "confirm" && decision !== "decline")) {
    return { status: "error", code: "unknown", issues: [], retryAfterS: null };
  }
  try {
    const outcome = await decideProposal(planId, decision);
    if (!outcome.ok) {
      const { ok: _ok, ...failure } = outcome;
      void _ok;
      return { status: "error", ...failure };
    }
    revalidatePath("/app/plan", "layout");
    return decision === "confirm"
      ? { status: "confirmed", version: outcome.plan.version }
      : { status: "declined", version: outcome.plan.version };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown", issues: [], retryAfterS: null };
  }
}
