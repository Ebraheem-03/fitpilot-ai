import Link from "next/link";
import type {
  AdjustmentCitation,
  AdjustmentSuggestion,
  AdjustmentSuggestions,
} from "@fitpilot/exercise-contracts";
import { ProposeButton } from "./ProposeButton";
import {
  ADJUSTMENTS_INTRO,
  ADJUSTMENTS_TITLE,
  BLOCKED_NOTE,
  NO_SUGGESTIONS,
  PENDING_NOTE,
  RULE_LABELS,
  citedLabel,
  prescriptionText,
  formatDay,
} from "./labels";

const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The sessions a rule used: date, link to its summary and what was recorded in it. */
function Citations({ citation }: { citation: AdjustmentCitation }) {
  return (
    <div className="text-sm">
      <p className="text-muted">
        {RULE_LABELS[citation.rule_id]}. Based on these workouts, newest first:
      </p>
      {citation.sessions.length === 0 ? (
        <p data-testid="citations-gone" className="text-muted">
          The workouts it was based on have been deleted.
        </p>
      ) : (
        <ul className="list-disc pl-5" data-testid="citations">
          {citation.sessions.map((session) => (
            <li key={session.session_id} data-testid="cited-session">
              <Link href={`/app/workouts/${session.session_id}/summary`} className="underline">
                {formatDay(session.completed_at)}
                <span className="sr-only"> workout summary</span>
              </Link>
              : {citedLabel(session)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Suggestion({ suggestion, name }: { suggestion: AdjustmentSuggestion; name: string }) {
  return (
    <li
      data-testid="suggestion"
      data-rule-id={suggestion.rule_id}
      data-exercise-id={suggestion.exercise_id}
      className="flex flex-col gap-2 rounded-xl border border-border p-4"
    >
      <p className="font-medium">
        {capitalise(suggestion.day_of_week)}: {name}{" "}
        <span className="font-normal" data-testid="suggestion-change">
          {prescriptionText(suggestion.before)} → {prescriptionText(suggestion.after)}
        </span>
      </p>
      <p className="text-sm" data-testid="suggestion-summary">
        {suggestion.summary}
      </p>
      <Citations citation={suggestion} />
    </li>
  );
}

/**
 * What the fixed rules would suggest for the current plan (FR-10), each with the workouts it used.
 * Suggestions are proposals only: accepting or declining one happens on the proposal itself.
 */
export function Adjustments({
  adjustments,
  names,
}: {
  adjustments: AdjustmentSuggestions;
  names: ReadonlyMap<string, string>;
}) {
  const nameOf = (id: string) => names.get(id) ?? id.replaceAll("_", " ");
  const { suggestions, pending, blocked } = adjustments;
  return (
    <section aria-labelledby="adjustments-heading" className="flex flex-col gap-3">
      <h2 id="adjustments-heading" className="text-lg font-semibold">
        {ADJUSTMENTS_TITLE}
      </h2>
      <p className="text-sm text-muted">{ADJUSTMENTS_INTRO}</p>

      {pending && (
        <div data-testid="pending-adjustments" className="flex flex-col gap-3">
          <p className="rounded-md border border-border bg-surface p-3 text-sm">{PENDING_NOTE}</p>
          <ul className="flex flex-col gap-3">
            {pending.citations.map((citation) => (
              <li
                key={`${citation.day_of_week}-${citation.exercise_id}`}
                data-testid="pending-citation"
                className="flex flex-col gap-1 rounded-xl border border-border p-4"
              >
                <p className="font-medium">
                  {capitalise(citation.day_of_week)}: {nameOf(citation.exercise_id)}
                </p>
                <Citations citation={citation} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {!pending && blocked && (
        <p
          data-testid="blocked-note"
          className="rounded-md border border-border bg-surface p-3 text-sm"
        >
          {BLOCKED_NOTE}{" "}
          <Link href="/app/plan" className="font-medium underline">
            Go to your plan
          </Link>
        </p>
      )}

      {suggestions.length === 0 ? (
        !pending && (
          <p
            data-testid="no-suggestions"
            className="rounded-xl border border-dashed border-border p-5"
          >
            {NO_SUGGESTIONS}
          </p>
        )
      ) : (
        <>
          <ul className="flex flex-col gap-3" data-testid="suggestions">
            {suggestions.map((suggestion) => (
              <Suggestion
                key={`${suggestion.day_of_week}-${suggestion.exercise_id}`}
                suggestion={suggestion}
                name={nameOf(suggestion.exercise_id)}
              />
            ))}
          </ul>
          {/* stays mounted after a click so its answer is not lost when the page refreshes */}
          <ProposeButton disabled={blocked} />
        </>
      )}
    </section>
  );
}
