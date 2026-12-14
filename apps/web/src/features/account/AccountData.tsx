"use client";
import { useEffect, useId, useRef, useState, useTransition } from "react";
import { signOut } from "../auth/actions";
import { discardOutbox } from "../workouts/outbox/browser";
import { clearAllStoredProgress } from "../workouts/useStoredProgress";
import { deleteAccountAction } from "./actions";

const CONFIRM_WORD = "DELETE";
const button =
  "rounded-md border border-border px-4 py-2 font-medium hover:bg-surface focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50";

/**
 * Profile page (FR-01): download everything FitPilot holds about you, or delete your account.
 * Deleting asks you to type DELETE, then removes the account, clears this device's workout queue
 * and saved progress, and signs you out.
 */
export function AccountData({ userId }: { userId: string }) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, startTransition] = useTransition();
  const inputRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const hintId = useId();

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    setTyped("");
    setError(null);
    openerRef.current?.focus();
  }

  function confirm(event: React.FormEvent) {
    event.preventDefault();
    if (typed !== CONFIRM_WORD) return;
    setError(null);
    startTransition(async () => {
      const result = await deleteAccountAction(typed).catch(() => ({ ok: false as const }));
      if (!result.ok) {
        setError("We couldn't delete your account. Nothing was removed. Please try again.");
        return;
      }
      // the account is gone: leave nothing of it on this device, then end the session
      await discardOutbox(userId).catch(() => undefined);
      clearAllStoredProgress(userId);
      await signOut();
    });
  }

  return (
    <section
      aria-labelledby="account-data-heading"
      data-testid="account-data"
      className="flex flex-col gap-3 rounded-xl border border-border p-5"
    >
      <h2 id="account-data-heading" className="font-semibold">
        Your data
      </h2>
      <p className="text-sm">
        Download a copy of everything FitPilot holds about you: profile, consents, plans, workouts,
        food preferences, meal plans, saved chats and gym memberships.
      </p>
      <div>
        <a href="/app/profile/export" download className={`${button} inline-block`}>
          Download my data
        </a>
      </div>

      <p className="text-sm text-muted">
        Deleting your account removes all of it for good. Gyms keep only an anonymous record that an
        account was removed.
      </p>
      <div>
        <button
          ref={openerRef}
          type="button"
          className={`${button} text-danger`}
          onClick={() => setOpen(true)}
        >
          Delete my account
        </button>
      </div>

      {open && (
        <div
          role="alertdialog"
          aria-modal="true"
          aria-labelledby={titleId}
          aria-describedby={hintId}
          data-testid="delete-account-dialog"
          className="flex flex-col gap-3 rounded-xl border border-danger p-4"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !busy) close();
          }}
        >
          <h3 id={titleId} className="font-semibold">
            Delete your account?
          </h3>
          <p id={hintId} className="text-sm">
            This deletes your profile, plans, workouts, food preferences, meal plans, chats and gym
            memberships, and signs you out. It can&apos;t be undone. Type {CONFIRM_WORD} to confirm.
          </p>
          <form onSubmit={confirm} className="flex flex-col gap-3">
            <label className="flex flex-col gap-1 text-sm font-medium">
              Type {CONFIRM_WORD}
              <input
                ref={inputRef}
                name="confirm"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                className="rounded-md border border-border bg-background px-3 py-2 text-base"
              />
            </label>
            {error && (
              <p role="alert" className="text-sm text-danger">
                {error}
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <button
                type="submit"
                className={`${button} text-danger`}
                disabled={busy || typed !== CONFIRM_WORD}
              >
                {busy ? "Deleting…" : "Delete my account"}
              </button>
              <button type="button" className={button} onClick={close} disabled={busy}>
                Cancel
              </button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}
