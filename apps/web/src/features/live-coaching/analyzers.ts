import { PushUpAnalyzer, SquatAnalyzer } from "@fitpilot/exercise-rules";
import type { Analyzer } from "./engine/engine";

/**
 * Exercises with live tracking, by catalogue `exercise_id` (the live page, the workout runner and
 * `canTrackLive` all go through `analyzerFor`; an exercise missing here is manual-only).
 *
 * TODO(M4 S1, FR-05): `dumbbell_biceps_curl: () => new CurlAnalyzer()` once the curl analyzer
 * ships. Then add its placement copy in `positioning.ts`, a mannequin feed (`FEED_SOURCES` in
 * `bench/feed-timeline.ts`, `FEEDS` in `tests/e2e/fake-camera.ts`), a Playwright project and a
 * `tests/e2e/live-curl.spec.ts` modelled on `live-push-up.spec.ts`.
 */
const ANALYZERS: ReadonlyMap<string, () => Analyzer> = new Map<string, () => Analyzer>([
  ["bodyweight_squat", () => new SquatAnalyzer()],
  ["push_up", () => new PushUpAnalyzer()],
]);

export const analyzerFor = (exerciseId: string): (() => Analyzer) | undefined =>
  ANALYZERS.get(exerciseId);
