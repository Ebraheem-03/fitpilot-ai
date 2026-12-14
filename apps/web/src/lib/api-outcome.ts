import "server-only";
import { ApiError } from "@/lib/api";

/**
 * A refusal the API explains (404 scope, 409 rule, 422 bad input), as data, so the UI can say
 * exactly what happened. Anything else (5xx, an unexpected status) is thrown as `ApiError`: the
 * caller's action maps it to "unknown", the page's error boundary shows it.
 */
export type Refusal = { ok: false; status: number; code: string };
export type Outcome<T> = { ok: true; data: T } | Refusal;

const EXPLAINED = new Set([404, 409, 422]);

export async function refusal(res: Response): Promise<Refusal> {
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  if (!EXPLAINED.has(res.status)) throw new ApiError(res.status, body);
  const detail = body?.detail;
  const code =
    detail !== null && typeof detail === "object" && "code" in detail
      ? String((detail as { code: unknown }).code)
      : res.status === 422
        ? "invalid"
        : "not_found";
  return { ok: false, status: res.status, code };
}

/** Parse a success with `parse`, or turn the refusal into data. */
export async function outcome<T>(res: Response, parse: (body: unknown) => T): Promise<Outcome<T>> {
  if (!res.ok) return refusal(res);
  return { ok: true, data: parse(res.status === 204 ? null : await res.json()) };
}
