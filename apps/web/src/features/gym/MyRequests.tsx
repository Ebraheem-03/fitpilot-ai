import type { MemberEscalationView } from "@fitpilot/exercise-contracts";
import {
  MEMBER_ESCALATION_STATUS,
  REASON_LABELS,
  formatDate,
  reasonLabel,
  resolutionLabel,
} from "@/lib/gym-labels";
import { SafetyNotice } from "./SafetyNotice";

/** The member's requests to their trainer, newest first, with the trainer's answer. */
export function MyRequests({ requests }: { requests: MemberEscalationView[] }) {
  return (
    <section aria-labelledby="requests-heading" id="requests" className="flex flex-col gap-2">
      <h2 id="requests-heading" className="text-lg font-semibold">
        Your requests to your trainer
      </h2>
      {requests.length === 0 ? (
        <p data-testid="no-requests" className="rounded-xl border border-dashed border-border p-5">
          You haven&apos;t asked your trainer anything yet.
        </p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-xl border border-border">
          {requests.map((r) => (
            <li
              key={r.id}
              data-testid="my-request"
              data-status={r.status}
              className="flex flex-col gap-1 px-4 py-3"
            >
              <p className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium">
                  {r.source === "trainer"
                    ? `Raised by your trainer: ${reasonLabel(r, REASON_LABELS).toLowerCase()}`
                    : reasonLabel(r, REASON_LABELS)}
                </span>
                <span className="text-sm text-muted">{formatDate(r.created_at)}</span>
              </p>
              <p className="text-sm" data-testid="my-request-status">
                {MEMBER_ESCALATION_STATUS[r.status]}
                {r.resolution_code && ` · ${resolutionLabel(r.resolution_code)}`}
                {r.resolved_at && ` on ${formatDate(r.resolved_at)}`}
              </p>
              {r.resolution_note && (
                <blockquote
                  className="border-l-2 border-brand pl-3 text-sm"
                  data-testid="my-request-answer"
                >
                  <span className="text-muted">Your trainer wrote: </span>
                  {r.resolution_note}
                </blockquote>
              )}
              {r.safety_notice && r.status !== "resolved" && <SafetyNotice />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
