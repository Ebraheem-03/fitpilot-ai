"use client";

import type { AdminAuditEvent } from "@fitpilot/exercise-contracts";
import { useState } from "react";
import { formatDateTime } from "@/lib/gym-labels";
import { loadAuditPageAction } from "./actions";
import { actorLabel, describeAudit } from "./audit-labels";
import { message } from "./state";

/** The gym's audit trail, newest first (ADR-0016 §6), with "Load more" for older events. */
export function AuditTrail({
  gymId,
  events: first,
  nextBefore: firstNext,
  names,
}: {
  gymId: string;
  events: AdminAuditEvent[];
  nextBefore: string | null;
  names: ReadonlyMap<string, string | null>;
}) {
  const [events, setEvents] = useState(first);
  const [next, setNext] = useState(firstNext);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function more() {
    if (!next) return;
    setBusy(true);
    setError(null);
    const result = await loadAuditPageAction({ gymId, before: next }).catch(() => null);
    setBusy(false);
    if (result?.ok) {
      const seen = new Set(events.map((e) => e.id));
      setEvents([...events, ...result.page.events.filter((e) => !seen.has(e.id))]);
      setNext(result.page.next_before);
    } else setError(message(result?.ok === false ? result.code : "unknown"));
  }

  return (
    <section aria-labelledby="audit-heading" className="flex flex-col gap-2">
      <h2 id="audit-heading" className="text-lg font-semibold">
        Audit trail
      </h2>
      {events.length === 0 ? (
        <p data-testid="no-audit" className="rounded-xl border border-dashed border-border p-5">
          Nothing has happened in this gym yet.
        </p>
      ) : (
        <ol
          className="flex flex-col divide-y divide-border rounded-xl border border-border"
          data-testid="audit-trail"
        >
          {events.map((e) => (
            <li
              key={e.id}
              data-testid="audit-event"
              data-action={e.action}
              className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2 text-sm"
            >
              <span>
                <span className="font-medium">{actorLabel(e)}</span>: {describeAudit(e, names)}
              </span>
              <time dateTime={e.created_at} className="text-muted">
                {formatDateTime(e.created_at)}
              </time>
            </li>
          ))}
        </ol>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {next && (
        <div>
          <button
            type="button"
            disabled={busy}
            onClick={() => void more()}
            className="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface disabled:opacity-50"
          >
            {busy ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </section>
  );
}
