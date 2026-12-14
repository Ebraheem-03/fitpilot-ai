import "server-only";
import { AccountExport } from "@fitpilot/exercise-contracts";
import { apiFetch, json } from "@/lib/api";

/**
 * The member's own account (FR-01, M5 S7): download everything FitPilot holds, or delete it.
 * There is no id in either call: the API acts on the signed-in member only.
 */

/** Everything the API holds about the caller, checked against the shared contract. */
export async function exportAccount(): Promise<AccountExport> {
  return AccountExport.parse(await json<unknown>(await apiFetch("/users/me/export")));
}

/** Deletes the account and all its data. True once the API confirmed (204). */
export async function deleteAccount(): Promise<boolean> {
  const res = await apiFetch("/users/me", {
    method: "DELETE",
    body: JSON.stringify({ confirm: "DELETE" }),
  });
  return res.status === 204;
}
