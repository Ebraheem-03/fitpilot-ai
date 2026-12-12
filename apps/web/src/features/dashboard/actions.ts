"use server";

import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import { proposeAdjustments } from "@/lib/api-progress";
import type { ProposeState } from "./propose-state";

/**
 * "Suggest these changes to my plan": the server recomputes the suggestions from the member's own
 * recorded sessions and stores ONE proposal. Nothing about their plan changes until they accept it
 * (the buttons on the proposal call `decideProposalAction`). Repeating the click replays the same
 * proposal: the API derives the idempotency key from the sessions it cites.
 */
export async function proposeAdjustmentsAction(_prev: ProposeState): Promise<ProposeState> {
  void _prev; // the form has no input: the server decides what to propose
  try {
    const outcome = await proposeAdjustments();
    if (!outcome.ok) return { status: "error", code: outcome.code };
    revalidatePath("/app/progress");
    revalidatePath("/app/plan", "layout");
    return { status: "proposed", planId: outcome.plan.id, replayed: outcome.replayed };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return { status: "error", code: "unknown" };
  }
}
