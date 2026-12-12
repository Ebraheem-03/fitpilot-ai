"use client";

import type { ChatConsentStatus } from "@fitpilot/exercise-contracts";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  deleteAllConversationsAction,
  grantChatConsentAction,
  withdrawChatConsentAction,
} from "./actions";
import type { ActionResult } from "./state";

/**
 * Whether chats are saved (ADR-0014). Separate from the camera-tracking consent. Saying no keeps
 * the coach working; nothing is saved then. Deleting all saved chats takes a second click.
 */
export function ChatConsent({
  consent,
  hasSaved,
}: {
  consent: ChatConsentStatus;
  hasSaved: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  async function act(fn: () => Promise<ActionResult>, failure: string, after?: () => void) {
    setBusy(true);
    setError(null);
    const res = await fn().catch(() => null);
    setBusy(false);
    if (res?.ok) {
      after?.();
      router.refresh();
    } else setError(failure);
  }

  const button =
    "rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface disabled:opacity-50";
  return (
    <section
      aria-labelledby="chat-saving-heading"
      data-testid="chat-consent"
      data-active={consent.active}
      className="flex flex-col gap-2 rounded-xl border border-border p-5"
    >
      <h2 id="chat-saving-heading" className="font-semibold">
        Saving your chats: {consent.active ? "on" : "off"}
      </h2>
      {consent.active ? (
        <p className="text-sm">
          Your messages and the coach&apos;s replies are saved to your account so you can come back
          to them, for 90 days, then deleted. Messages about health, pain or medication are never
          saved. Only you can see them.
        </p>
      ) : (
        <p className="text-sm">
          The coach works without saving anything: each chat disappears when you leave the page, and
          the coach doesn&apos;t remember earlier messages. If you agree, your messages and the
          coach&apos;s replies are saved to your account for 90 days (never messages about health,
          pain or medication), and you can delete them at any time.
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {consent.active ? (
          <button
            type="button"
            disabled={busy}
            className={button}
            onClick={() =>
              void act(withdrawChatConsentAction, "We couldn't turn saving off. Please try again.")
            }
          >
            Stop saving my chats
          </button>
        ) : (
          <button
            type="button"
            disabled={busy}
            className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-50"
            onClick={() =>
              void act(grantChatConsentAction, "We couldn't turn saving on. Please try again.")
            }
          >
            Save my chats
          </button>
        )}
        {hasSaved &&
          (confirming ? (
            <>
              <button
                type="button"
                disabled={busy}
                className={`${button} text-danger`}
                onClick={() =>
                  void act(
                    deleteAllConversationsAction,
                    "We couldn't delete your chats. Please try again.",
                    () => {
                      setConfirming(false);
                      router.replace("/app/assistant");
                    },
                  )
                }
              >
                Yes, delete all saved chats
              </button>
              <button type="button" className={button} onClick={() => setConfirming(false)}>
                Cancel
              </button>
            </>
          ) : (
            <button type="button" className={button} onClick={() => setConfirming(true)}>
              Delete all saved chats
            </button>
          ))}
      </div>
      {!consent.active && hasSaved && (
        <p className="text-sm text-muted">
          Chats you saved earlier stay until you delete them or they are 90 days old.
        </p>
      )}
    </section>
  );
}
