import Link from "next/link";
import type { ExerciseProgress, ProgressSummary } from "@fitpilot/exercise-contracts";
import {
  NO_EXERCISES,
  NO_SESSIONS,
  RECORDED_ONLY_NOTE,
  WEEKS_OPTIONS,
  formatDay,
  pointLabel,
  reportedLabel,
  weekLabel,
} from "./labels";

/** How many of an exercise's latest sessions the list shows (the API sends up to 60). */
const RECENT = 5;

const humanRule = (ruleId: string) => ruleId.replaceAll(".", " ").replaceAll("_", " ");

function Stat({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <div className="rounded-xl border border-border p-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}

function WeeklyBars({ weeks }: { weeks: ProgressSummary["consistency"]["weeks_detail"] }) {
  const most = Math.max(1, ...weeks.map((w) => w.sessions_completed));
  return (
    <ol className="flex flex-col gap-1.5" data-testid="weekly-sessions">
      {weeks.map((week) => (
        <li
          key={week.week_start}
          data-testid="week-row"
          data-week-start={week.week_start}
          className="grid grid-cols-[8rem_1fr_6rem] items-center gap-3 text-sm"
        >
          <span className="text-muted">{weekLabel(week.week_start)}</span>
          <span aria-hidden="true" className="h-2.5 rounded-full bg-surface">
            <span
              className="block h-2.5 rounded-full bg-brand"
              style={{ width: `${(week.sessions_completed / most) * 100}%` }}
            />
          </span>
          <span data-testid="week-count">
            {week.sessions_completed} {week.sessions_completed === 1 ? "workout" : "workouts"}
          </span>
        </li>
      ))}
    </ol>
  );
}

function ExerciseCard({
  exercise,
  name,
  linkSessions,
}: {
  exercise: ExerciseProgress;
  name: string;
  linkSessions: boolean;
}) {
  const recent = exercise.points.slice(-RECENT).reverse();
  const cues = Object.entries(exercise.cue_counts);
  const total =
    exercise.total_reps > 0
      ? `${exercise.total_reps} reps`
      : exercise.total_duration_s > 0
        ? `${exercise.total_duration_s} s`
        : null;
  return (
    <li
      data-testid="exercise-progress"
      data-exercise-id={exercise.exercise_id}
      className="flex flex-col gap-3 rounded-xl border border-border p-4"
    >
      <div>
        <h3 className="font-medium">{name}</h3>
        <p className="text-sm text-muted" data-testid="exercise-totals">
          Recorded in {exercise.sessions_done}{" "}
          {exercise.sessions_done === 1 ? "workout" : "workouts"}
          {exercise.sessions_skipped > 0 && `, skipped in ${exercise.sessions_skipped}`}
          {exercise.total_sets > 0 &&
            ` · ${exercise.total_sets} ${exercise.total_sets === 1 ? "set" : "sets"}`}
          {total && ` · ${total} in total`}
        </p>
        {cues.length > 0 && (
          <p className="text-sm text-muted" data-testid="exercise-cues">
            Cues shown ({exercise.cue_count}):{" "}
            {cues.map(([rule, count]) => `${humanRule(rule)} × ${count}`).join(", ")}
          </p>
        )}
      </div>
      <ol className="flex flex-col divide-y divide-border text-sm" data-testid="exercise-points">
        {recent.map((point) => (
          <li
            key={point.session_id}
            className="flex flex-wrap items-baseline justify-between gap-2 py-1.5"
          >
            {linkSessions ? (
              <Link href={`/app/workouts/${point.session_id}/summary`} className="underline">
                {formatDay(point.completed_at)}
                <span className="sr-only"> workout summary</span>
              </Link>
            ) : (
              <span>{formatDay(point.completed_at)}</span>
            )}
            <span>
              {pointLabel(point)}
              {!point.skipped && ` · ${reportedLabel(point.perceived_difficulty)}`}
            </span>
          </li>
        ))}
      </ol>
    </li>
  );
}

/**
 * The member's progress (FR-10): consistency, completion and per-exercise totals over a window of
 * weeks. Describes recorded activity only (see labels.ts). `viewer="trainer"` is the same view on
 * the trainer's member page (FR-11): no links into the member's own pages, fixed window.
 */
export function ProgressView({
  progress,
  names,
  viewer = "member",
}: {
  progress: ProgressSummary;
  names: ReadonlyMap<string, string>;
  viewer?: "member" | "trainer";
}) {
  const { consistency, completion } = progress;
  const target = consistency.target_days_per_week;
  const own = viewer === "member";
  return (
    <div className="flex flex-col gap-6">
      {own && (
        <nav aria-label="Time period" className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-muted">Show the last</span>
          {WEEKS_OPTIONS.map((weeks) =>
            weeks === progress.weeks ? (
              <span key={weeks} aria-current="page" className="font-semibold underline">
                {weeks} weeks
              </span>
            ) : (
              <Link key={weeks} href={`/app/progress?weeks=${weeks}`} className="underline">
                {weeks} weeks
              </Link>
            ),
          )}
        </nav>
      )}

      <section aria-labelledby="consistency-heading" className="flex flex-col gap-3">
        <h2 id="consistency-heading" className="text-lg font-semibold">
          Consistency
        </h2>
        {completion.sessions_completed === 0 ? (
          <p
            data-testid="no-sessions"
            className="rounded-xl border border-dashed border-border p-5"
          >
            {own ? (
              <>
                {NO_SESSIONS}{" "}
                <Link href="/app/plan" className="font-medium underline">
                  Start one from your plan
                </Link>
                .
              </>
            ) : (
              "No workout has been recorded in this period yet."
            )}
          </p>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat
                label="Workouts completed"
                value={String(consistency.sessions_completed)}
                testId="stat-completed"
              />
              <Stat
                label={own ? "Days you trained" : "Days trained"}
                value={String(consistency.active_days)}
                testId="stat-active-days"
              />
              <Stat
                label="Workouts started"
                value={String(completion.sessions_started)}
                testId="stat-started"
              />
              <Stat
                label={
                  target === null
                    ? `Weeks at ${own ? "your" : "the"} plan's pace`
                    : `Weeks with ${target} or more workouts`
                }
                value={
                  consistency.weeks_at_target === null
                    ? "No plan"
                    : `${consistency.weeks_at_target} of ${progress.weeks}`
                }
                testId="stat-weeks-at-target"
              />
            </dl>
            <WeeklyBars weeks={consistency.weeks_detail} />
          </>
        )}
      </section>

      <section aria-labelledby="exercises-heading" className="flex flex-col gap-3">
        <h2 id="exercises-heading" className="text-lg font-semibold">
          By exercise
        </h2>
        {progress.exercises.length === 0 ? (
          <p
            data-testid="no-exercises"
            className="rounded-xl border border-dashed border-border p-5"
          >
            {NO_EXERCISES}
          </p>
        ) : (
          <>
            <p className="text-sm text-muted" data-testid="completion-line">
              {completion.exercises_recorded} exercise{" "}
              {completion.exercises_recorded === 1 ? "entry" : "entries"} recorded
              {completion.exercises_skipped > 0 && `, ${completion.exercises_skipped} skipped`}.
            </p>
            <ul className="flex flex-col gap-3">
              {progress.exercises.map((exercise) => (
                <ExerciseCard
                  key={exercise.exercise_id}
                  exercise={exercise}
                  linkSessions={own}
                  name={
                    names.get(exercise.exercise_id) ?? exercise.exercise_id.replaceAll("_", " ")
                  }
                />
              ))}
            </ul>
          </>
        )}
      </section>

      <p className="text-sm text-muted" data-testid="recorded-only-note">
        {RECORDED_ONLY_NOTE}
      </p>
    </div>
  );
}
