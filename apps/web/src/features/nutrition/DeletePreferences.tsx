"use client";
import { useEffect, useRef, useState, useTransition } from "react";
import { deletePreferencesAction } from "./actions";

const button =
  "rounded-md border border-border px-4 py-2 font-medium hover:bg-surface focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50";

/**
 * FR-08 (ADR-0013): remove the saved food preferences, allergies included. To clear only the
 * allergies, untick them in the form above and save. Meal plans already made stay.
 */
export function DeletePreferences() {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, startTransition] = useTransition();
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (asking) cancelRef.current?.focus();
  }, [asking]);

  function remove() {
    setError(null);
    startTransition(async () => {
      const result = await deletePreferencesAction().catch(() => ({ ok: false }));
      if (result.ok) setAsking(false);
      else setError("We couldn't delete your food preferences. Please try again.");
    });
  }

  return (
    <div data-testid="delete-preferences" className="flex flex-col gap-2">
      <p className="text-sm text-muted">
        To clear only your allergies, untick them above and save. Or delete everything you told us
        about food, allergies included.
      </p>
      {!asking ? (
        <div>
          <button type="button" className={button} onClick={() => setAsking(true)}>
            Delete my food preferences
          </button>
        </div>
      ) : (
        <div role="alertdialog" aria-labelledby="delete-prefs-q" className="flex flex-col gap-2">
          <p id="delete-prefs-q" className="text-sm font-medium">
            Delete your food preferences and allergies? Meal plans you already have stay; a new one
            needs your preferences again.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={`${button} text-danger`}
              onClick={remove}
              disabled={busy}
            >
              {busy ? "Deleting…" : "Delete"}
            </button>
            <button
              ref={cancelRef}
              type="button"
              className={button}
              onClick={() => setAsking(false)}
              disabled={busy}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
