import { PushUpAnalyzer, SquatAnalyzer } from "@fitpilot/exercise-rules";
import type { Analyzer } from "./engine/engine";

/**
 * Exercises with live tracking, by catalogue `exercise_id` (the live page, the workout runner and
 * `canTrackLive` all go through `analyzerFor`; an exercise missing here is manual-only).
 *
 * Curl: `CurlAnalyzer` exists in `@fitpilot/exercise-rules` and passes its gate only on the full
 * pose model's landmarks, which the app doesn't run (ADR-0010). It stays unregistered, so the curl
 * stays a 3D demo with manual sets, until the owner approves the full model after
 * `make bench-phone` (ADR-0015 amendment 2026-12-14). To enable it then: switch the curl's
 * runtime model (ADR-0010 change), register `dumbbell_biceps_curl: () => new CurlAnalyzer()` here,
 * mark the curl tracked in the catalogue (`camera_views` front and side, `required_landmarks`,
 * `ruleset_version` 1), add its placement copy in `positioning.ts`, a mannequin feed
 * (`FEED_SOURCES` in `bench/feed-timeline.ts`, `FEEDS` in `tests/e2e/fake-camera.ts`), a Playwright
 * project and a `tests/e2e/live-curl.spec.ts` modelled on `live-push-up.spec.ts`.
 */
const ANALYZERS: ReadonlyMap<string, () => Analyzer> = new Map<string, () => Analyzer>([
  ["bodyweight_squat", () => new SquatAnalyzer()],
  ["push_up", () => new PushUpAnalyzer()],
]);

export const analyzerFor = (exerciseId: string): (() => Analyzer) | undefined =>
  ANALYZERS.get(exerciseId);
