"use client";

import {
  ESCALATION_RESOLUTIONS,
  GYM_LIMITS,
  type EscalationView,
} from "@fitpilot/exercise-contracts";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import {
  ESCALATION_SOURCE_LABELS,
  RESOLUTION_LABELS,
  SAFETY_NOTICE,
  TRAINER_ESCALATION_STATUS,
  TRAINER_REASON_LABELS,
  formatDateTime,
  nameOrFallback,
  reasonLabel,
} from "@/lib/gym-labels";
import { acknowledgeAction, resolveAction } from "./actions";
import { QUEUE_ERRORS, message } from "./state";

const button =
  "rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface disabled:opacity-50";

/**
 * The trainer's escalation queue (FR-11, ADR-0016 §5): open and acknowledged requests of their
 * assigned members, newest first (the API sends only these by default). Acknowledge, or resolve with a fixed code and an optional note
 * that the member sees.
 */
export function EscalationQueue({
  escalations,
  names,
}: {
  escalations: EscalationView[];
  /** member id → display name, from the trainer's member list */
  names: ReadonlyMap<string, string | null>;
}) {
  const waiting = escalations.filter((e) => e.status !== "resolved");
  return (
    <section aria-labelledby="queue-heading" className="flex flex-col gap-2">
      <h2 id="queue-heading" className="text-lg font-semibold">
        Escalations
      </h2>
      {waiting.length === 0 ? (
        <p
          data-testid="no-escalations"
          className="rounded-xl border border-dashed border-border p-5"
        >
          Nothing is waiting for you.
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {waiting.map((e) => (
            <EscalationItem
              key={e.id}
              escalation={e}
              name={nameOrFallback(names.get(e.member_id) ?? null)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function EscalationItem({ escalation: e, name }: { escalation: EscalationView; name: string }) {
  const router = useRouter();
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resolution, setResolution] = useState("");
  const [note, setNote] = useState("");

  async function act(fn: () => Promise<{ ok: boolean; code?: string }>) {
    setBusy(true);
    setError(null);
    const result = await fn().catch(() => ({ ok: false, code: "unknown" }));
    setBusy(false);
    if (result.ok) router.refresh();
    else setError(message(QUEUE_ERRORS, result.code ?? "unknown"));
  }

  const pain = e.reason_code === "pain_or_discomfort";
  return (
    <li
      aria-labelledby={`${id}-title`}
      data-testid="escalation"
      data-status={e.status}
      className="flex flex-col gap-2 rounded-xl border border-border p-4"
    >
      <h3 id={`${id}-title`} className="font-medium">
        {name}: {reasonLabel(e, TRAINER_REASON_LABELS)}
      </h3>
      <p className="text-sm text-muted">
        {TRAINER_ESCALATION_STATUS[e.status]} · {ESCALATION_SOURCE_LABELS[e.source]} ·{" "}
        {formatDateTime(e.created_at)} ·{" "}
        <Link href={`/app/trainer/members/${e.member_id}`} className="underline">
          Open {name}&apos;s training
        </Link>
      </p>
      {e.note && (
        <blockquote className="border-l-2 border-border pl-3 text-sm">{e.note}</blockquote>
      )}
      {pain && (
        <p className="text-sm font-medium" role="note">
          The member was told: &ldquo;{SAFETY_NOTICE}&rdquo;
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {e.status === "open" && (
        <div>
          <button
            type="button"
            disabled={busy}
            className={button}
            onClick={() => void act(() => acknowledgeAction(e.id))}
          >
            Acknowledge
          </button>
        </div>
      )}
      <form
        className="flex flex-col gap-2"
        aria-label={`Resolve ${name}'s escalation`}
        onSubmit={(event) => {
          event.preventDefault();
          void act(() => resolveAction({ escalationId: e.id, resolutionCode: resolution, note }));
        }}
      >
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-resolution`} className="text-sm font-medium">
            Resolution
          </label>
          <select
            id={`${id}-resolution`}
            required
            value={resolution}
            onChange={(ev) => setResolution(ev.target.value)}
            className="w-fit rounded-md border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="" disabled>
              Choose how you resolved it
            </option>
            {ESCALATION_RESOLUTIONS.map((r) => (
              <option key={r} value={r}>
                {RESOLUTION_LABELS[r]}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-note`} className="text-sm font-medium">
            Note for the member (optional)
          </label>
          <textarea
            id={`${id}-note`}
            rows={2}
            maxLength={GYM_LIMITS.noteLength}
            value={note}
            onChange={(ev) => setNote(ev.target.value)}
            aria-describedby={`${id}-note-hint`}
            className="w-full max-w-lg rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          <span id={`${id}-note-hint`} className="text-sm text-muted">
            The member sees this note with your resolution. Up to {GYM_LIMITS.noteLength}{" "}
            characters.
          </span>
        </div>
        <div>
          <button
            type="submit"
            disabled={busy}
            className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
          >
            Resolve
          </button>
        </div>
      </form>
    </li>
  );
}
