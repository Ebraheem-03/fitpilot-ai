"use server";

import { unstable_rethrow } from "next/navigation";
import { deleteAccount } from "@/lib/api-account";

export type DeleteAccountResult = { ok: true } | { ok: false };

/**
 * Delete the signed-in member's account. Server actions are public endpoints, so the typed
 * confirmation is checked here as well as in the dialog (and again by the API).
 */
export async function deleteAccountAction(confirm: string): Promise<DeleteAccountResult> {
  if (confirm !== "DELETE") return { ok: false };
  try {
    return { ok: await deleteAccount() };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch must pass through
    return { ok: false };
  }
}
