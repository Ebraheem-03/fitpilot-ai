import { describe, expect, it } from "vitest";
import { SystemHealth } from "../src";

const http = () => ({
  requests: 3,
  client_errors: 1,
  server_errors: 0,
  p50_ms: 10,
  p95_ms: 50,
  routes: [
    {
      method: "GET",
      route: "/api/v1/workout-sessions/{session_id}",
      requests: 3,
      client_errors: 1,
      server_errors: 0,
      p50_ms: 10,
      p95_ms: 50,
    },
  ],
});
const llm = () => ({
  calls: 2,
  failures: 1,
  failures_by_code: { invalid_output: 1 },
  p50_ms: 1200,
  p95_ms: 1500,
  tokens_in: 100,
  tokens_out: 50,
  billed_cost_usd: 0,
  estimated_cost_usd: 0.0001,
  features: [
    {
      feature: "plans",
      calls: 2,
      failures: 1,
      failures_by_code: { invalid_output: 1 },
      p50_ms: 1200,
      p95_ms: 1500,
      tokens_in: 100,
      tokens_out: 50,
      billed_cost_usd: 0,
      estimated_cost_usd: 0.0001,
    },
  ],
});
export const healthFixture = () => ({
  service: { name: "fitpilot-api", version: "0.1.0", env: "test" },
  generated_at: "2026-12-14T10:00:00+00:00",
  started_at: "2026-12-14T09:00:00+00:00",
  uptime_s: 3600,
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
  privacy: { window_s: 3600, last_window_counts: { "coach.not_answered": 1 } },
});

describe("SystemHealth", () => {
  it("accepts an aggregate-only report", () => {
    expect(SystemHealth.parse(healthFixture()).tracking.unreliable_share).toBe(0.5);
  });

  it("rejects a path with a query string or spaces (routes are templates)", () => {
    const h = healthFixture();
    h.http.window.routes[0]!.route = "/api/v1/workout-sessions/123?x=a b";
    expect(SystemHealth.safeParse(h).success).toBe(false);
  });

  it("rejects extra fields such as a member id", () => {
    const h = { ...healthFixture(), tracking: { ...healthFixture().tracking, user_id: "x" } };
    expect(SystemHealth.safeParse(h).success).toBe(false);
  });

  it("rejects a free-text failure code", () => {
    const h = healthFixture();
    h.llm.window.failures_by_code = { "Provider said: no": 1 } as never;
    expect(SystemHealth.safeParse(h).success).toBe(false);
  });
});
