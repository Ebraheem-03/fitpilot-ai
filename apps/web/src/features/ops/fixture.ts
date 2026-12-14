import type { SystemHealth } from "@fitpilot/exercise-contracts";

/** A valid system-health report for tests (aggregates only, like the real one). */
export function healthFixture(overrides: Partial<SystemHealth> = {}): SystemHealth {
  const http = (): SystemHealth["http"]["window"] => ({
    requests: 12,
    client_errors: 2,
    server_errors: 1,
    p50_ms: 20,
    p95_ms: 300,
    routes: [
      {
        method: "GET",
        route: "/api/v1/workout-sessions/{session_id}",
        requests: 9,
        client_errors: 2,
        server_errors: 0,
        p50_ms: 20,
        p95_ms: 50,
      },
      {
        method: "POST",
        route: "/api/v1/training-plans/generate",
        requests: 3,
        client_errors: 0,
        server_errors: 1,
        p50_ms: 1500,
        p95_ms: 3000,
      },
    ],
  });
  const llm = (): SystemHealth["llm"]["window"] => ({
    calls: 3,
    failures: 1,
    failures_by_code: { invalid_output: 1 },
    p50_ms: 1500,
    p95_ms: 2000,
    tokens_in: 3000,
    tokens_out: 1200,
    billed_cost_usd: 0,
    estimated_cost_usd: 0.00117,
    features: [
      {
        feature: "plans",
        calls: 3,
        failures: 1,
        failures_by_code: { invalid_output: 1 },
        p50_ms: 1500,
        p95_ms: 2000,
        tokens_in: 3000,
        tokens_out: 1200,
        billed_cost_usd: 0,
        estimated_cost_usd: 0.00117,
      },
    ],
  });
  return {
    service: { name: "fitpilot-api", version: "0.1.0", env: "test" },
    generated_at: "2026-12-14T10:00:00+00:00",
    started_at: "2026-12-14T07:30:00+00:00",
    uptime_s: 9000,
    readiness: { status: "ready", reason: null },
    window: { minutes: 60, bucket_seconds: 60 },
    http: { window: http(), since_start: http() },
    llm: { window: llm(), since_start: llm() },
    tracking: {
      window_days: 7,
      since: "2026-12-07T10:00:00+00:00",
      sessions_completed: 4,
      sessions_using_camera: 2,
      sessions_with_unreliable_tracking: 1,
      unreliable_share: 0.5,
      reasons: [{ reason: "low_light", spans: 2, duration_ms: 4000 }],
      exercises: [
        {
          exercise_id: "bodyweight_squat",
          sessions_using_camera: 2,
          sessions_with_unreliable_tracking: 1,
          unreliable_share: 0.5,
          tracking_degraded_ms: 4000,
          avg_tracking_confidence: 0.82,
        },
      ],
    },
    privacy: { window_s: 3600, last_window_counts: {} },
    ...overrides,
  };
}
