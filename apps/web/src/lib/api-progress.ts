import "server-only";
import {
  AdjustmentSuggestions,
  ProgressSummary,
  TrainingPlanResource,
} from "@fitpilot/exercise-contracts";
import { ApiError, apiFetch, json } from "@/lib/api";

/** Server-side calls for /progress (FR-10). Every response is parsed with the shared zod contract. */

/** The member's recorded activity over the last `weeks` weeks (1 to 26). */
export async function getProgress(weeks = 8): Promise<ProgressSummary> {
  return ProgressSummary.parse(await json<unknown>(await apiFetch(`/progress?weeks=${weeks}`)));
}

/** What the fixed rules would propose now, with the sessions each one cites. */
export async function getAdjustments(): Promise<AdjustmentSuggestions> {
  return AdjustmentSuggestions.parse(await json<unknown>(await apiFetch("/progress/adjustments")));
}

export type ProposeAdjustmentsOutcome =
  | { ok: true; plan: TrainingPlanResource; replayed: boolean }
  | { ok: false; code: ProposeAdjustmentsFailure };

export type ProposeAdjustmentsFailure =
  | "no_adjustments"
  | "proposal_pending"
  | "plan_change_invalid"
  | "modification_limit_reached"
  | "plan_not_found"
  | "profile_required";

const KNOWN: readonly ProposeAdjustmentsFailure[] = [
  "no_adjustments",
  "proposal_pending",
  "plan_change_invalid",
  "modification_limit_reached",
  "plan_not_found",
  "profile_required",
];

/**
 * Ask the server to store the current suggestions as ONE proposal. The server recomputes them
 * from the member's own sessions (the request has no body); the result is a proposal, never a
 * change to the plan. A refusal the API explains comes back as data; anything else throws.
 */
export async function proposeAdjustments(): Promise<ProposeAdjustmentsOutcome> {
  const res = await apiFetch("/progress/adjustments/propose", { method: "POST" });
  if (res.ok) {
    return {
      ok: true,
      plan: TrainingPlanResource.parse(await res.json()),
      replayed: res.headers.get("Idempotent-Replayed") === "true",
    };
  }
  const body = (await res.json().catch(() => null)) as { detail?: { code?: string } } | null;
  const code = KNOWN.find((c) => c === body?.detail?.code);
  if (!code) throw new ApiError(res.status, body);
  return { ok: false, code };
}
