"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { rotateJoinCodeAction } from "./actions";
import { message } from "./state";

const button =
  "rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface disabled:opacity-50";

/** The gym's name and join code: copy it, or rotate it (two clicks; the old code stops working). */
export function JoinCodeCard({
  gymId,
  gymName,
  joinCode,
}: {
  gymId: string;
  gymName: string;
  joinCode: string;
}) {
  const router = useRouter();
  const [code, setCode] = useState(joinCode);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function copy() {
    setError(null);
    try {
      await navigator.clipboard.writeText(code);
      setStatus("Join code copied.");
    } catch {
      setStatus(null);
      setError("Couldn't copy. Select the code and copy it yourself.");
    }
  }

  async function rotate() {
    setBusy(true);
    setError(null);
    const result = await rotateJoinCodeAction(gymId).catch(() => null);
    setBusy(false);
    setConfirming(false);
    if (result?.ok) {
      setCode(result.joinCode);
      setStatus("New join code made. The old one no longer works.");
      router.refresh();
    } else setError(message(result?.ok === false ? result.code : "unknown"));
  }

  return (
    <header className="flex flex-col gap-3 rounded-xl border border-border p-5">
      <h1 className="text-2xl font-semibold tracking-tight">{gymName}</h1>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm text-muted" id="join-code-label">
          Join code
        </span>
        <code
          aria-labelledby="join-code-label"
          data-testid="join-code"
          className="rounded-md bg-surface px-3 py-1.5 font-mono text-lg tracking-widest"
        >
          {code}
        </code>
        <button type="button" className={button} onClick={() => void copy()}>
          Copy join code
        </button>
        {confirming ? (
          <>
            <button
              type="button"
              disabled={busy}
              className={`${button} text-danger`}
              aria-describedby="rotate-warning"
              onClick={() => void rotate()}
            >
              Yes, make a new code
            </button>
            <button type="button" className={button} onClick={() => setConfirming(false)}>
              Cancel
            </button>
            <p id="rotate-warning" className="w-full text-sm">
              The current code stops working at once. Members already in the gym stay.
            </p>
          </>
        ) : (
          <button type="button" className={button} onClick={() => setConfirming(true)}>
            Rotate join code
          </button>
        )}
      </div>
      <p className="text-sm text-muted">
        Give this code to people who should join {gymName}. Anyone with it can join.
      </p>
      <div role="status" aria-live="polite" className="text-sm">
        {status}
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </header>
  );
}
