import type { SystemHealth } from "@fitpilot/exercise-contracts";
import type { ReactNode } from "react";
import { NONE, codes, countWithShare, duration, ms, percent, usd } from "./format";

/**
 * Platform-admin system health (FR-13). Renders the API's aggregates as plain tables: no member
 * data exists in the response, so none can show here. Server-rendered, no client JS.
 */

type Row = { key: string; cells: ReactNode[] };

/** A captioned table; the first cell of each row is its header. Scrolls on its own when narrow. */
function DataTable({
  caption,
  columns,
  rows,
  testId,
}: {
  caption: string;
  columns: string[];
  rows: Row[];
  testId: string;
}) {
  return (
    <div
      role="region"
      aria-label={caption}
      tabIndex={0}
      className="overflow-x-auto rounded-xl border border-border focus-visible:outline-2 focus-visible:outline-brand"
    >
      <table className="w-full text-left text-sm" data-testid={testId}>
        <caption className="px-3 pt-3 pb-1 text-left font-medium">{caption}</caption>
        <thead>
          <tr className="border-b border-border text-muted">
            {columns.map((column, i) => (
              <th
                key={column}
                scope="col"
                className={`px-3 py-2 font-medium ${i > 0 ? "text-right" : ""}`}
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b border-border last:border-b-0">
              {row.cells.map((cell, i) =>
                i === 0 ? (
                  <th key={i} scope="row" className="px-3 py-2 font-normal break-all">
                    {cell}
                  </th>
                ) : (
                  <td key={i} className="px-3 py-2 text-right tabular-nums">
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = `section-${title.toLowerCase().replaceAll(" ", "-")}`;
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-muted">{children}</p>;
}

const words = (code: string) => code.replaceAll("_", " ");

function HttpSection({ health }: { health: SystemHealth }) {
  const { window: w, since_start: s } = health.http;
  const minutes = health.window.minutes;
  return (
    <Section title="Requests">
      <DataTable
        caption="API requests"
        testId="http-totals"
        columns={["", `Last ${minutes} min`, "Since start"]}
        rows={[
          { key: "requests", cells: ["Requests", w.requests, s.requests] },
          {
            key: "4xx",
            cells: [
              "Client errors (4xx)",
              countWithShare(w.client_errors, w.requests),
              countWithShare(s.client_errors, s.requests),
            ],
          },
          {
            key: "5xx",
            cells: [
              "Server errors (5xx)",
              countWithShare(w.server_errors, w.requests),
              countWithShare(s.server_errors, s.requests),
            ],
          },
          { key: "p50", cells: ["Median latency (p50)", ms(w.p50_ms), ms(s.p50_ms)] },
          { key: "p95", cells: ["95th percentile latency", ms(w.p95_ms), ms(s.p95_ms)] },
        ]}
      />
      {w.routes.length === 0 ? (
        <Empty>No requests in the last {minutes} minutes.</Empty>
      ) : (
        <DataTable
          caption={`Requests per route, last ${minutes} min`}
          testId="http-routes"
          columns={["Route", "Requests", "4xx", "5xx", "p50", "p95"]}
          rows={w.routes.map((r) => ({
            key: `${r.method} ${r.route}`,
            cells: [
              <span key="route" className="font-mono text-xs">
                {r.method} {r.route}
              </span>,
              r.requests,
              r.client_errors,
              r.server_errors,
              ms(r.p50_ms),
              ms(r.p95_ms),
            ],
          }))}
        />
      )}
    </Section>
  );
}

function LlmSection({ health }: { health: SystemHealth }) {
  const { window: w, since_start: s } = health.llm;
  const minutes = health.window.minutes;
  return (
    <Section title="AI generation">
      <DataTable
        caption="Model calls"
        testId="llm-totals"
        columns={["", `Last ${minutes} min`, "Since start"]}
        rows={[
          { key: "calls", cells: ["Calls", w.calls, s.calls] },
          {
            key: "failures",
            cells: [
              "Failed calls",
              countWithShare(w.failures, w.calls),
              countWithShare(s.failures, s.calls),
            ],
          },
          {
            key: "codes",
            cells: ["Failures by reason", codes(w.failures_by_code), codes(s.failures_by_code)],
          },
          { key: "p50", cells: ["Median latency (p50)", ms(w.p50_ms), ms(s.p50_ms)] },
          { key: "p95", cells: ["95th percentile latency", ms(w.p95_ms), ms(s.p95_ms)] },
          {
            key: "tokens",
            cells: [
              "Tokens (prompt + completion)",
              `${w.tokens_in} + ${w.tokens_out}`,
              `${s.tokens_in} + ${s.tokens_out}`,
            ],
          },
          {
            key: "estimated",
            cells: [
              "Estimated cost (list price)",
              usd(w.estimated_cost_usd),
              usd(s.estimated_cost_usd),
            ],
          },
          { key: "billed", cells: ["Billed cost", usd(w.billed_cost_usd), usd(s.billed_cost_usd)] },
        ]}
      />
      {w.features.length === 0 ? (
        <Empty>No model calls in the last {minutes} minutes.</Empty>
      ) : (
        <DataTable
          caption={`Model calls per feature, last ${minutes} min`}
          testId="llm-features"
          columns={["Feature", "Calls", "Failed", "Reasons", "p50", "p95", "Tokens", "Est. cost"]}
          rows={w.features.map((f) => ({
            key: f.feature,
            cells: [
              f.feature,
              f.calls,
              f.failures,
              codes(f.failures_by_code),
              ms(f.p50_ms),
              ms(f.p95_ms),
              f.tokens_in + f.tokens_out,
              usd(f.estimated_cost_usd),
            ],
          }))}
        />
      )}
    </Section>
  );
}

function TrackingSection({ health }: { health: SystemHealth }) {
  const t = health.tracking;
  return (
    <Section title="Pose tracking">
      <p className="text-sm text-muted">
        From workouts completed in the last {t.window_days} days. Unreliable tracking means the
        camera reported a period where it could not follow the movement; feedback is withheld then.
      </p>
      <DataTable
        caption="Tracked workouts"
        testId="tracking-totals"
        columns={["", "Workouts"]}
        rows={[
          { key: "completed", cells: ["Completed", t.sessions_completed] },
          { key: "camera", cells: ["Used the camera", t.sessions_using_camera] },
          {
            key: "unreliable",
            cells: [
              "Had unreliable tracking",
              t.unreliable_share === null
                ? String(t.sessions_with_unreliable_tracking)
                : `${t.sessions_with_unreliable_tracking} (${percent(t.unreliable_share)})`,
            ],
          },
        ]}
      />
      {t.reasons.length > 0 && (
        <DataTable
          caption="Why tracking was unreliable"
          testId="tracking-reasons"
          columns={["Reason", "Periods", "Total time"]}
          rows={t.reasons.map((r) => ({
            key: r.reason,
            cells: [words(r.reason), r.spans, ms(r.duration_ms)],
          }))}
        />
      )}
      {t.exercises.length === 0 ? (
        <Empty>No workout used the camera in this period.</Empty>
      ) : (
        <DataTable
          caption="Tracking per exercise"
          testId="tracking-exercises"
          columns={[
            "Exercise",
            "Camera workouts",
            "Unreliable",
            "Share",
            "Unreliable time",
            "Avg. confidence",
          ]}
          rows={t.exercises.map((e) => ({
            key: e.exercise_id,
            cells: [
              <span key="id" className="font-mono text-xs">
                {e.exercise_id}
              </span>,
              e.sessions_using_camera,
              e.sessions_with_unreliable_tracking,
              percent(e.unreliable_share),
              ms(e.tracking_degraded_ms),
              e.avg_tracking_confidence === null ? NONE : e.avg_tracking_confidence.toFixed(2),
            ],
          }))}
        />
      )}
    </Section>
  );
}

function PrivacySection({ health }: { health: SystemHealth }) {
  const counts = Object.entries(health.privacy.last_window_counts);
  return (
    <Section title="Health-topic counts">
      <p className="text-sm text-muted">
        Exchanges that are never logged one by one (a referral, a question the assistant
        doesn&apos;t answer), counted per {duration(health.privacy.window_s)}. Only the last
        finished period is shown.
      </p>
      {counts.length === 0 ? (
        <Empty>None in the last finished period.</Empty>
      ) : (
        <DataTable
          caption="Last finished period"
          testId="privacy-counts"
          columns={["Counter", "Count"]}
          rows={counts.map(([name, n]) => ({ key: name, cells: [words(name), n] }))}
        />
      )}
    </Section>
  );
}

export function SystemHealthView({ health }: { health: SystemHealth }) {
  const ready = health.readiness.status === "ready";
  return (
    <div className="flex flex-col gap-8">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="service-info">
        <div className="rounded-xl border border-border p-3">
          <dt className="text-sm text-muted">Status</dt>
          <dd className="mt-1 font-semibold" data-testid="readiness">
            {ready ? "Ready" : `Not ready: ${words(health.readiness.reason ?? "unknown")}`}
          </dd>
        </div>
        <div className="rounded-xl border border-border p-3">
          <dt className="text-sm text-muted">Version</dt>
          <dd className="mt-1 font-semibold">
            {health.service.version} ({health.service.env})
          </dd>
        </div>
        <div className="rounded-xl border border-border p-3">
          <dt className="text-sm text-muted">Up for</dt>
          <dd className="mt-1 font-semibold">{duration(health.uptime_s)}</dd>
        </div>
        <div className="rounded-xl border border-border p-3">
          <dt className="text-sm text-muted">Report time (UTC)</dt>
          <dd className="mt-1 font-semibold">
            <time dateTime={health.generated_at}>
              {health.generated_at.slice(0, 16).replace("T", " ")}
            </time>
          </dd>
        </div>
      </dl>
      <p className="text-sm text-muted">
        Request and AI figures are counted inside one API process: the last {health.window.minutes}{" "}
        minutes, and totals since it started. They reset when the API restarts. No member data is
        collected or shown here.
      </p>
      <HttpSection health={health} />
      <LlmSection health={health} />
      <TrackingSection health={health} />
      <PrivacySection health={health} />
    </div>
  );
}
