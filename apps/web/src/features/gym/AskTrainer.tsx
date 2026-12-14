"use client";

import {
  ESCALATION_REASONS,
  GYM_LIMITS,
  type EscalationReason,
  type MemberEscalationView,
} from "@fitpilot/exercise-contracts";
import { useActionState, useId, useState } from "react";
import { MEMBER_ESCALATION_STATUS, REASON_LABELS, formatDate, reasonLabel } from "@/lib/gym-labels";
import { askTrainerAction } from "./actions";
import { ASK_ERRORS, ASK_IDLE, message } from "./state";
import { SafetyNotice } from "./SafetyNotice";

const button = "rounded-md border border-border px-4 py-2 font-medium hover:bg-surface";

/**
 * "Ask my trainer" (FR-11, ADR-0016 §5): a fixed reason and an optional note. Only one request is
 * open at a time, so an open one is shown instead of the button. Pain or discomfort shows a fixed
 * safety line before anything is sent.
 */
export function AskTrainer({
  gymId,
  trainerName,
  open,
}: {
  gymId: string;
  trainerName: string | null;
  /** the member's open (or acknowledged) request, if any */
  open: MemberEscalationView | null;
}) {
  const [state, formAction, pending] = useActionState(askTrainerAction, ASK_IDLE);
  const [showForm, setShowForm] = useState(false);
  const [reason, setReason] = useState<EscalationReason | "">("");
  const id = useId();
  const current = open ?? (state.status === "sent" ? state.escalation : null);
  const who = trainerName ?? "your trainer";

  if (current) {
    return (
      <section
        aria-labelledby={`${id}-heading`}
        data-testid="open-request"
        className="flex flex-col gap-2 rounded-xl border border-border p-5"
      >
        <h2 id={`${id}-heading`} className="font-semibold">
          Your request to {who}
        </h2>
        <p role="status">
          {reasonLabel(current, REASON_LABELS)}: {MEMBER_ESCALATION_STATUS[current.status]} (sent{" "}
          {formatDate(current.created_at)}).{" "}
          {state.status === "sent" && state.existing && "You already had this request open. "}
          You can ask again once {who} has answered it.
        </p>
        {current.safety_notice && <SafetyNotice />}
      </section>
    );
  }

  return (
    <section
      aria-labelledby={`${id}-heading`}
      data-testid="ask-trainer"
      className="flex flex-col gap-3 rounded-xl border border-border p-5"
    >
      <h2 id={`${id}-heading`} className="font-semibold">
        Need {who}&apos;s help?
      </h2>
      {!showForm ? (
        <div>
          <button type="button" className={button} onClick={() => setShowForm(true)}>
            Ask my trainer
          </button>
        </div>
      ) : (
        <form action={formAction} aria-busy={pending} className="flex flex-col gap-3">
          <input type="hidden" name="gym_id" value={gymId} />
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-reason`} className="text-sm font-medium">
              What is it about?
            </label>
            <select
              id={`${id}-reason`}
              name="reason_code"
              required
              value={reason}
              onChange={(e) => setReason(e.target.value as EscalationReason)}
              className="w-fit rounded-md border border-border bg-background px-3 py-2"
            >
              <option value="" disabled>
                Choose a reason
              </option>
              {ESCALATION_REASONS.map((r) => (
                <option key={r} value={r}>
                  {REASON_LABELS[r]}
                </option>
              ))}
            </select>
          </div>
          {reason === "pain_or_discomfort" && <SafetyNotice />}
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-note`} className="text-sm font-medium">
              Note for {who} (optional)
            </label>
            <textarea
              id={`${id}-note`}
              name="note"
              rows={3}
              maxLength={GYM_LIMITS.noteLength}
              aria-describedby={`${id}-note-hint`}
              className="w-full max-w-lg rounded-md border border-border bg-background px-3 py-2"
            />
            <span id={`${id}-note-hint`} className="text-sm text-muted">
              Up to {GYM_LIMITS.noteLength} characters. Only {who} sees it.
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="submit"
              disabled={pending}
              className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
            >
              {pending ? "Sending…" : "Send request"}
            </button>
            <button type="button" className={button} onClick={() => setShowForm(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      <div role="status" aria-live="polite">
        {state.status === "error" && (
          <p role="alert" className="text-danger" data-testid={`ask-error-${state.code}`}>
            {message(ASK_ERRORS, state.code)}
          </p>
        )}
      </div>
    </section>
  );
}
