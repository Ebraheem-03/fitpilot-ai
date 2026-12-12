"use server";

import { CHAT_CONSENT_VERSION, COACH_LIMITS } from "@fitpilot/exercise-contracts";
import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import {
  deleteAllConversations,
  deleteConversation,
  grantChatConsent,
  isConversationId,
  sendCoachMessage,
  withdrawChatConsent,
} from "@/lib/api-coach";
import type { ActionResult, SendResult } from "./state";

const KEY = /^[A-Za-z0-9_.:-]{8,128}$/;
const PAGE = "/app/assistant";
const UNKNOWN: SendResult = { status: "error", code: "unknown", retryAfterS: null };

/**
 * Send one message to the coach. The browser makes one idempotency key per message and keeps it
 * for retries, so a retried send never gets a second answer or makes a second proposal.
 */
export async function sendCoachMessageAction(input: {
  key: string;
  message: string;
  conversationId: string | null;
}): Promise<SendResult> {
  const message = String(input.message ?? "").trim();
  const conversationId = input.conversationId ?? null;
  if (
    !KEY.test(String(input.key ?? "")) ||
    message.length === 0 ||
    message.length > COACH_LIMITS.messageLength ||
    (conversationId !== null && !isConversationId(conversationId))
  ) {
    return UNKNOWN;
  }
  try {
    const outcome = await sendCoachMessage(input.key, message, conversationId);
    if (!outcome.ok) {
      return { status: "error", code: outcome.code, retryAfterS: outcome.retryAfterS };
    }
    if (outcome.reply.stored) revalidatePath(PAGE);
    // a proposal is listed on the plan page
    if (outcome.reply.assistant_message.proposal) revalidatePath("/app/plan");
    return { status: "reply", reply: outcome.reply, replayed: outcome.replayed };
  } catch (e) {
    unstable_rethrow(e); // redirect("/session-expired") from apiFetch
    return UNKNOWN;
  }
}

async function run(fn: () => Promise<unknown>): Promise<ActionResult> {
  try {
    await fn();
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false };
  }
  revalidatePath(PAGE);
  return { ok: true };
}

/** Agree to saving chats (ADR-0014): the copy shown is CHAT_CONSENT_VERSION. */
export async function grantChatConsentAction(): Promise<ActionResult> {
  return run(() => grantChatConsent(CHAT_CONSENT_VERSION));
}

/** Stop saving new messages. Saved chats stay until deleted or 90 days old. */
export async function withdrawChatConsentAction(): Promise<ActionResult> {
  return run(() => withdrawChatConsent());
}

export async function deleteConversationAction(id: string): Promise<ActionResult> {
  if (!isConversationId(String(id ?? ""))) return { ok: false };
  return run(async () => {
    if (!(await deleteConversation(id))) throw new Error("not found");
  });
}

export async function deleteAllConversationsAction(): Promise<ActionResult> {
  return run(() => deleteAllConversations());
}
