import type { TrainerSessionSummary } from "@fitpilot/exercise-contracts";
import type { ReactNode } from "react";
import { formatDateTime } from "@/lib/gym-labels";

/** The member's last completed workouts, newest first, without their notes; each opens to its
 * summary. */
export function RecentWorkouts({
  sessions,
  detail,
}: {
  sessions: TrainerSessionSummary[];
  /** the full summary of one workout (the page passes the shared summary view) */
  detail: (session: TrainerSessionSummary) => ReactNode;
}) {
  return (
    <section aria-labelledby="recent-workouts-heading" className="flex flex-col gap-2">
      <h2 id="recent-workouts-heading" className="text-lg font-semibold">
        Recent workouts
      </h2>
      {sessions.length === 0 ? (
        <p data-testid="no-workouts" className="rounded-xl border border-dashed border-border p-5">
          No completed workouts yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {sessions.map((s) => {
            const done = s.exercises.filter((e) => e.status === "completed").length;
            const skipped = s.exercises.length - done;
            return (
              <li key={s.session_id} data-testid="recent-workout">
                <details className="rounded-xl border border-border">
                  <summary className="cursor-pointer px-4 py-3">
                    <span className="font-medium">
                      {s.completed_at ? formatDateTime(s.completed_at) : "Not finished"}
                    </span>
                    <span className="text-sm text-muted">
                      {" "}
                      · {done} done{skipped > 0 ? `, ${skipped} skipped` : ""}
                      {s.perceived_difficulty !== null &&
                        ` · felt ${s.perceived_difficulty} out of 10`}
                    </span>
                  </summary>
                  <div className="border-t border-border px-4 py-3">{detail(s)}</div>
                </details>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
