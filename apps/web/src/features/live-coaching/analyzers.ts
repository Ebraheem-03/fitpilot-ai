import { PushUpAnalyzer, SquatAnalyzer } from "@fitpilot/exercise-rules";
import type { Analyzer } from "./engine/engine";

/**
 * Exercises with live tracking, by catalogue `exercise_id` (the live page, the workout runner and
 * `canTrackLive` all go through `analyzerFor`; an exercise missing here is manual-only).
 *
 * TODO(M5, FR-05): curl tracking is deferred to M5 by owner decision (2026-12-14, see ADR-0015
 * status); in M4 the curl stays a 3D demo with manual sets. To add it: register
 * `dumbbell_biceps_curl: () => new CurlAnalyzer()` here, then add its placement copy in `positioning.ts`, a mannequin feed (`FEED_SOURCES` in
 * `bench/feed-timeline.ts`, `FEEDS` in `tests/e2e/fake-camera.ts`), a Playwright project and a
 * `tests/e2e/live-curl.spec.ts` modelled on `live-push-up.spec.ts`.
 */
const ANALYZERS: ReadonlyMap<string, () => Analyzer> = new Map<string, () => Analyzer>([
  ["bodyweight_squat", () => new SquatAnalyzer()],
  ["push_up", () => new PushUpAnalyzer()],
]);

export const analyzerFor = (exerciseId: string): (() => Analyzer) | undefined =>
  ANALYZERS.get(exerciseId);
