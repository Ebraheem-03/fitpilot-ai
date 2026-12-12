import type { CitedCue, CoachMessage } from "@fitpilot/exercise-contracts";
import { explainCue } from "@fitpilot/exercise-rules";
import Link from "next/link";
import { PROPOSAL_ERROR_TITLES, PROPOSAL_STATUS_LABELS } from "./labels";

/**
 * One message. The assistant's text is shown as the API returned it (composed by the server
 * around what the backend did). What the backend did is shown from structured fields, not text:
 * a proposal links to the plan page where only the member can accept it; cited cues show the
 * approved rule's own wording from `@fitpilot/exercise-rules`, never model text (FR-06).
 */
export function MessageView({ message }: { message: CoachMessage }) {
  const mine = message.role === "member";
  return (
    <li
      data-testid="coach-message"
      data-role={message.role}
      data-outcome={message.outcome ?? undefined}
      className={`flex flex-col gap-2 rounded-xl p-4 ${
        mine ? "ml-8 bg-surface" : "mr-8 border border-border"
      } ${message.outcome === "routed" ? "border-l-4 border-l-danger" : ""}`}
    >
      <p className="sr-only">{mine ? "You said:" : "Coach:"}</p>
      <p className="whitespace-pre-line" data-testid="coach-message-content">
        {message.content}
      </p>
      {message.proposal && <ProposalNote proposal={message.proposal} />}
      {message.proposal_error && (
        <div data-testid="coach-proposal-not-made" className="text-sm">
          <p className="font-medium">{PROPOSAL_ERROR_TITLES[message.proposal_error.code]}</p>
          {message.proposal_error.issues.length > 0 && (
            <ul className="list-disc pl-5 text-muted">
              {message.proposal_error.issues.map((issue, i) => (
                <li key={`${issue.code}-${i}`}>{issue.message}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {message.cited_cues.length > 0 && <CitedCues cues={message.cited_cues} />}
    </li>
  );
}

function ProposalNote({ proposal }: { proposal: NonNullable<CoachMessage["proposal"]> }) {
  const waiting = proposal.status === "proposed";
  return (
    <div
      data-testid="coach-proposal"
      data-status={proposal.status}
      className="rounded-md bg-surface p-3 text-sm"
    >
      <p>
        Proposed change, version {proposal.version}:{" "}
        <span data-testid="coach-proposal-status">{PROPOSAL_STATUS_LABELS[proposal.status]}</span>.
      </p>
      {waiting ? (
        <Link href="/app/plan#proposals-heading" className="font-medium underline">
          Review it and decide on your plan page
        </Link>
      ) : (
        <Link href={`/app/plan/${proposal.plan_id}`} className="font-medium underline">
          See this version
        </Link>
      )}
    </div>
  );
}

function CitedCues({ cues }: { cues: CitedCue[] }) {
  return (
    <ul className="flex flex-col gap-2 text-sm" aria-label="Cues from your saved workouts">
      {cues.map((cue) => {
        const rule = explainCue(cue.message_id);
        return (
          <li
            key={cue.rule_id}
            data-testid="coach-cited-cue"
            data-rule-id={cue.rule_id}
            className="rounded-md bg-surface p-3"
          >
            {/* no approved text for an unknown rule: show nothing made up */}
            <p className="font-medium">{rule?.message ?? "A cue was shown."}</p>
            {rule && <p className="text-muted">{rule.explanation}</p>}
            <p className="text-muted">
              Shown {cue.times_shown} {cue.times_shown === 1 ? "time" : "times"} in your recent
              workouts. Last time:{" "}
              {Object.entries(cue.last_measurements)
                .map(([key, value]) => {
                  const m = rule?.measurements[key];
                  const unit = m?.unit === "deg" ? "°" : m?.unit === "ms" ? " ms" : "";
                  return `${m?.label ?? key} ${Math.round(value)}${unit}`;
                })
                .join(", ")}
              .{" "}
              <Link href={`/app/workouts/${cue.session_id}/summary`} className="underline">
                See that workout
              </Link>
            </p>
          </li>
        );
      })}
    </ul>
  );
}
