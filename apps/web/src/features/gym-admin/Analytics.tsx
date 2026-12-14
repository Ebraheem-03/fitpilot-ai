import type { GymAnalytics } from "@fitpilot/exercise-contracts";

const WEEK = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const weekLabel = (date: string) => WEEK.format(new Date(`${date}T00:00:00Z`));

function Tile({ label, value, testId }: { label: string; value: number; testId: string }) {
  return (
    <div className="rounded-xl border border-border p-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}

/** Gym aggregates (FR-11): counts only, never a member's data (blueprint §7). */
export function Analytics({ analytics }: { analytics: GymAnalytics }) {
  return (
    <section aria-labelledby="analytics-heading" className="flex flex-col gap-3">
      <h2 id="analytics-heading" className="text-lg font-semibold">
        At a glance
      </h2>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Tile label="Active members" value={analytics.members_active} testId="tile-active" />
        <Tile label="Paused" value={analytics.members_paused} testId="tile-paused" />
        <Tile label="Cancelled" value={analytics.members_cancelled} testId="tile-cancelled" />
        <Tile label="Trainers" value={analytics.trainers} testId="tile-trainers" />
        <Tile
          label="Members without a trainer"
          value={analytics.members_without_trainer}
          testId="tile-without-trainer"
        />
        <Tile
          label="Open escalations"
          value={analytics.open_escalations}
          testId="tile-open-escalations"
        />
      </dl>
      <SessionsChart weeks={analytics.sessions_per_week} />
    </section>
  );
}

const W = 320;
const H = 120;
const PAD = 18;

/**
 * Completed workouts per week (8 weeks, oldest first) as a small bar chart. The SVG has a title
 * and description; the same numbers are in a table under it, for screen readers and anyone who
 * prefers numbers.
 */
export function SessionsChart({ weeks }: { weeks: GymAnalytics["sessions_per_week"] }) {
  const most = Math.max(1, ...weeks.map((w) => w.sessions_completed));
  const slot = W / weeks.length;
  const total = weeks.reduce((n, w) => n + w.sessions_completed, 0);
  return (
    <figure className="flex flex-col gap-2" data-testid="sessions-chart">
      <figcaption className="font-medium">Workouts completed per week</figcaption>
      <svg
        viewBox={`0 0 ${W} ${H + PAD}`}
        role="img"
        aria-labelledby="sessions-chart-title sessions-chart-desc"
        className="w-full max-w-md"
      >
        <title id="sessions-chart-title">Workouts completed per week, last 8 weeks</title>
        <desc id="sessions-chart-desc">
          {`${total} workouts in total; from ${weekLabel(weeks[0]!.week_start)} to the week of ${weekLabel(weeks.at(-1)!.week_start)}. The table below lists each week.`}
        </desc>
        <line x1={0} y1={H} x2={W} y2={H} className="stroke-border" />
        {weeks.map((w, i) => {
          const h = (w.sessions_completed / most) * (H - 14);
          return (
            <g key={w.week_start}>
              <rect
                x={i * slot + slot * 0.2}
                y={H - h}
                width={slot * 0.6}
                height={h}
                rx={2}
                className="fill-brand"
              />
              <text
                x={i * slot + slot / 2}
                y={H - h - 3}
                textAnchor="middle"
                className="fill-foreground text-[9px]"
              >
                {w.sessions_completed}
              </text>
              <text
                x={i * slot + slot / 2}
                y={H + 12}
                textAnchor="middle"
                className="fill-muted text-[8px]"
              >
                {weekLabel(w.week_start)}
              </text>
            </g>
          );
        })}
      </svg>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted">Show as a table</summary>
        <table className="mt-2 text-left" data-testid="sessions-table">
          <caption className="sr-only">Workouts completed per week</caption>
          <thead>
            <tr>
              <th scope="col" className="pr-6 font-medium">
                Week starting
              </th>
              <th scope="col" className="font-medium">
                Workouts
              </th>
            </tr>
          </thead>
          <tbody>
            {weeks.map((w) => (
              <tr key={w.week_start}>
                <td className="pr-6">{weekLabel(w.week_start)}</td>
                <td>{w.sessions_completed}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
