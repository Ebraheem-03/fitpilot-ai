import "server-only";
import {
  ChatConsentStatus,
  CoachConversation,
  CoachConversationSummary,
  CoachReply,
} from "@fitpilot/exercise-contracts";
import type { CoachErrorCode } from "@/features/coach/state";
import { ApiError, apiFetch, json } from "@/lib/api";

/**
 * Server-side calls for the coaching assistant (FR-09, ADR-0014). Every response is parsed with
 * the shared zod contract; the page shows only what the API returned, so a reply never says more
 * than the backend did.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const isConversationId = (id: string): boolean => UUID.test(id);

/** Chat-storage consent, or null before the member has a profile. */
export async function getChatConsent(): Promise<ChatConsentStatus | null> {
  const res = await apiFetch("/coach/consent");
  if (res.status === 409) return null;
  return ChatConsentStatus.parse(await json<unknown>(res));
}

export async function grantChatConsent(version: number): Promise<ChatConsentStatus> {
  return ChatConsentStatus.parse(
    await json<unknown>(
      await apiFetch("/coach/consent", { method: "PUT", body: JSON.stringify({ version }) }),
    ),
  );
}

export async function withdrawChatConsent(): Promise<ChatConsentStatus> {
  return ChatConsentStatus.parse(
    await json<unknown>(await apiFetch("/coach/consent", { method: "DELETE" })),
  );
}

export async function listConversations(): Promise<CoachConversationSummary[]> {
  return CoachConversationSummary.array().parse(
    await json<unknown>(await apiFetch("/coach/conversations")),
  );
}

/** One of the caller's saved conversations, or null (another member's is also a 404). */
export async function getConversation(id: string): Promise<CoachConversation | null> {
  if (!isConversationId(id)) return null;
  const res = await apiFetch(`/coach/conversations/${id}`);
  if (res.status === 404) return null;
  return CoachConversation.parse(await json<unknown>(res));
}

/** true when deleted; false when it was not (or no longer) the caller's. */
export async function deleteConversation(id: string): Promise<boolean> {
  if (!isConversationId(id)) return false;
  const res = await apiFetch(`/coach/conversations/${id}`, { method: "DELETE" });
  if (res.status === 404) return false;
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
  return true;
}

export async function deleteAllConversations(): Promise<void> {
  const res = await apiFetch("/coach/conversations", { method: "DELETE" });
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
}

export type SendOutcome =
  | { ok: true; reply: CoachReply; replayed: boolean }
  | { ok: false; code: CoachErrorCode; retryAfterS: number | null };

const KNOWN: readonly Exclude<CoachErrorCode, "unknown">[] = [
  "profile_required",
  "chat_consent_required",
  "conversation_not_found",
  "idempotency_key_reused",
  "coach_limit_reached",
  "coach_busy",
  "ai_unavailable",
];

/** Known failures come back as data; a reply is never fabricated on failure. */
export async function sendCoachMessage(
  idempotencyKey: string,
  message: string,
  conversationId: string | null,
): Promise<SendOutcome> {
  const res = await apiFetch("/coach/messages", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });
  if (res.ok) {
    return {
      ok: true,
      reply: CoachReply.parse(await res.json()),
      replayed: res.headers.get("Idempotent-Replayed") === "true",
    };
  }
  const body = (await res.json().catch(() => null)) as { detail?: { code?: string } } | null;
  const code = KNOWN.find((c) => c === body?.detail?.code);
  if (!code) throw new ApiError(res.status, body);
  const retry = Number(res.headers.get("Retry-After"));
  return {
    ok: false,
    code,
    retryAfterS: Number.isFinite(retry) && retry > 0 ? Math.ceil(retry) : null,
  };
}
