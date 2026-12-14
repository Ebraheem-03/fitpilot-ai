import { z } from "zod";
import { TrackingDegradedReason } from "./session-events";

/**
 * System health for platform admins (FR-13, M5 S6): `GET /api/v1/admin/system-health`.
 *
 * Aggregates only. No member, request or gym ids, no names, no message or plan text. HTTP and LLM
 * figures are in-process counters (per API process, reset on restart): the last `window.minutes`
 * in one-minute buckets plus totals since the process started. Latency percentiles come from a
 * fixed-bucket histogram: the upper bound of the bucket holding the nearest-rank sample, capped by
 * the slowest observation. Tracking reliability is read from saved sessions of the last
 * `tracking.window_days` days. Pydantic mirror: `services/api/app/schemas/system_health.py`.
 */

export const SYSTEM_HEALTH_LIMITS = {
  routes: 200,
  exercises: 100,
} as const;

/** A route template (`/api/v1/workout-sessions/{session_id}`) or `unmatched`, never a raw path. */
const RouteTemplate = z
  .string()
  .regex(/^(unmatched|\/[A-Za-z0-9_\-/{}.]*)$/)
  .max(200);
const Slug = z
  .string()
  .regex(/^[a-z0-9_]{1,48}$/)
  .max(48);
const CounterName = z
  .string()
  .regex(/^[a-z0-9_]+(\.[a-z0-9_]+)*$/)
  .max(64);
const ExerciseId = z
  .string()
  .regex(/^[a-z0-9_]+$/)
  .max(64);
const Count = z.number().int().min(0);
const Ms = z.number().min(0);
const Usd = z.number().min(0);
const Share = z.number().min(0).max(1);
const Timestamp = z.string().datetime({ offset: true });

export const HTTP_METHOD_LABELS = [
  "GET",
  "HEAD",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
  "OPTIONS",
  "OTHER",
] as const;
export const LLM_FEATURES = ["plans", "nutrition", "coach", "other"] as const;

const HttpStatsShape = {
  requests: Count,
  /** 4xx answers */
  client_errors: Count,
  /** 5xx answers */
  server_errors: Count,
  /** null when there were no requests */
  p50_ms: Ms.nullable(),
  p95_ms: Ms.nullable(),
};

export const HttpRouteStats = z.strictObject({
  method: z.enum(HTTP_METHOD_LABELS),
  route: RouteTemplate,
  ...HttpStatsShape,
});

/** All routes together, then per route (busiest first). */
export const HttpStats = z.strictObject({
  ...HttpStatsShape,
  routes: z.array(HttpRouteStats).max(SYSTEM_HEALTH_LIMITS.routes),
});

const LlmStatsShape = {
  calls: Count,
  failures: Count,
  /** outcome code -> count: invalid_output, rate_limited, provider_busy, timeout, auth, budget_refused, … */
  failures_by_code: z.record(Slug, Count),
  p50_ms: Ms.nullable(),
  p95_ms: Ms.nullable(),
  tokens_in: Count,
  tokens_out: Count,
  /** what was actually billed (0 on a free tier) */
  billed_cost_usd: Usd,
  /** list price of the tokens used (ADR-0006 pricing table) */
  estimated_cost_usd: Usd,
};

export const LlmFeatureStats = z.strictObject({
  feature: z.enum(LLM_FEATURES),
  ...LlmStatsShape,
});

export const LlmStats = z.strictObject({
  ...LlmStatsShape,
  features: z.array(LlmFeatureStats).max(LLM_FEATURES.length),
});

export const TrackingReasonStats = z.strictObject({
  reason: TrackingDegradedReason,
  /** tracking_degraded spans recorded */
  spans: Count,
  duration_ms: Count,
});

export const TrackingExerciseStats = z.strictObject({
  exercise_id: ExerciseId,
  /** completed sessions where the camera tracked this exercise (any tracking event) */
  sessions_using_camera: Count,
  /** of those, sessions with at least one period of unreliable tracking */
  sessions_with_unreliable_tracking: Count,
  /** null when no session used the camera */
  unreliable_share: Share.nullable(),
  tracking_degraded_ms: Count,
  /** mean confidence of counted reps (performance records); null when no rep was counted */
  avg_tracking_confidence: Share.nullable(),
});

export const TrackingStats = z.strictObject({
  window_days: z.number().int().min(1).max(31),
  since: Timestamp,
  sessions_completed: Count,
  sessions_using_camera: Count,
  sessions_with_unreliable_tracking: Count,
  unreliable_share: Share.nullable(),
  reasons: z.array(TrackingReasonStats).max(TrackingDegradedReason.options.length),
  /** most camera sessions first */
  exercises: z.array(TrackingExerciseStats).max(SYSTEM_HEALTH_LIMITS.exercises),
});

export const NOT_READY_REASONS = ["database_unreachable", "migrations_not_at_head"] as const;

export const SystemHealth = z.strictObject({
  service: z.strictObject({
    name: z.literal("fitpilot-api"),
    version: z.string().max(32),
    env: z.string().max(32),
  }),
  generated_at: Timestamp,
  started_at: Timestamp,
  uptime_s: z.number().min(0),
  readiness: z.strictObject({
    status: z.enum(["ready", "not_ready"]),
    /** null when ready */
    reason: z.enum(NOT_READY_REASONS).nullable(),
  }),
  window: z.strictObject({
    minutes: z.number().int().min(1).max(1440),
    bucket_seconds: z.number().int().min(1),
  }),
  http: z.strictObject({ window: HttpStats, since_start: HttpStats }),
  llm: z.strictObject({ window: LlmStats, since_start: LlmStats }),
  tracking: TrackingStats,
  /**
   * Health-topic counts that are never logged one by one (ADR-0013, ADR-0014 §8), from the last
   * COMPLETED window only, exactly what the unlinked `privacy.counts` log line already holds. The
   * live, unfinished window is never shown: it would time-stamp single events.
   */
  privacy: z.strictObject({
    window_s: z.number().int().min(1),
    last_window_counts: z.record(CounterName, Count),
  }),
});

export type SystemHealth = z.infer<typeof SystemHealth>;
export type HttpStats = z.infer<typeof HttpStats>;
export type LlmStats = z.infer<typeof LlmStats>;
export type TrackingStats = z.infer<typeof TrackingStats>;
