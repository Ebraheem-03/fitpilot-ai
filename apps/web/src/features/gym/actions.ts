"use server";

import { GymJoinRequest, MemberEscalationRequest } from "@fitpilot/exercise-contracts";
import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import { askTrainer, isUuid, joinGym, leaveGym } from "@/lib/api-gym";
import type { ActionResult, AskState, JoinState } from "./state";

const text = (value: FormDataEntryValue | null): string | null => {
  const trimmed = String(value ?? "").trim();
  return trimmed === "" ? null : trimmed;
};

function refresh() {
  revalidatePath("/app/gym");
  revalidatePath("/app/plan");
  revalidatePath("/app/profile");
}

/**
 * Join a gym by its code (FR-11, ADR-0016 §1). The consent box must be ticked: without it nothing
 * is sent. The code is case-insensitive for people, upper case for the API.
 */
export async function joinGymAction(_prev: JoinState, form: FormData): Promise<JoinState> {
  if (form.get("sharing_consent") !== "on") return { status: "error", code: "consent_required" };
  const parsed = GymJoinRequest.safeParse({
    join_code: String(form.get("join_code") ?? "")
      .trim()
      .toUpperCase(),
    display_name: String(form.get("display_name") ?? ""),
    sharing_consent: true,
  });
  if (!parsed.success) return { status: "error", code: "invalid" };
  try {
    const result = await joinGym(parsed.data);
    if (!result.ok) return { status: "error", code: result.code };
    refresh();
    return { status: "joined", gymName: result.data.gym_name };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return { status: "error", code: "unknown" };
  }
}

/** Leave the gym: trainers lose access at once and the member's requests are deleted. */
export async function leaveGymAction(gymId: string): Promise<ActionResult> {
  if (!isUuid(String(gymId))) return { ok: false, code: "not_found" };
  try {
    const result = await leaveGym(gymId);
    if (!result.ok) return { ok: false, code: result.code };
    refresh();
    return { ok: true };
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false, code: "unknown" };
  }
}

/** "Ask my trainer": a fixed reason and an optional note. Asking again returns the open one. */
export async function askTrainerAction(_prev: AskState, form: FormData): Promise<AskState> {
  const gymId = text(form.get("gym_id"));
  const parsed = MemberEscalationRequest.safeParse({
    reason_code: form.get("reason_code"),
    note: text(form.get("note")),
    gym_id: gymId && isUuid(gymId) ? gymId : null,
  });
  if (!parsed.success) return { status: "error", code: "invalid" };
  try {
    const result = await askTrainer(parsed.data);
    if (!result.ok) return { status: "error", code: result.code };
    refresh();
    return { status: "sent", escalation: result.data, existing: result.existing };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown" };
  }
}
