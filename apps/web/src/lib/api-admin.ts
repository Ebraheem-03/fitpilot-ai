import "server-only";
import { SystemHealth } from "@fitpilot/exercise-contracts";
import { apiFetch, json } from "@/lib/api";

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
