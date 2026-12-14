import { join } from "node:path";
import {
  type FeedPlan,
  SHALLOW_MOTION,
} from "../../src/features/live-coaching/bench/feed-timeline";

/** Synthetic camera feeds for the live-coaching e2e (ADR-0010 §8); generated, gitignored. */
export const FAKE_CAMERA_Y4M = join(__dirname, ".generated", "mannequin-squat.y4m");

/**
 * 10 s standing (covers model download + warm-up on a cold CI dev server), then 6 squat loops of
 * 4 s; loop 3 shows an empty room. Ground truth: 5 reps, all full depth (no cue).
 */
export const FEED_PLAN: FeedPlan = {
  width: 320,
  height: 240,
  fps: 15,
  leadInMs: 10_000,
  loops: 6,
  hiddenLoops: [3],
};
export const FEED_REPS = 5;

export const SHALLOW_CAMERA_Y4M = join(__dirname, ".generated", "mannequin-shallow-squat.y4m");

/**
 * The cue feed (live-cues.spec.ts): 10 s standing, then 7 shallow squats of 3.5 s down to a knee
 * angle of about 130° (`SHALLOW_MOTION`: counted, and `squat.depth.shallow` fires); loop 1 shows
 * an empty room. Ground truth: 6 reps. With the cue selector's 20 s cooldown, the depth cue is
 * shown on rep 1 (and withdrawn when the room empties a second later) and again on the last rep
 * (21 s later).
 */
export const SHALLOW_FEED_PLAN: FeedPlan = {
  width: 320,
  height: 240,
  fps: 15,
  leadInMs: 10_000,
  loops: 7,
  hiddenLoops: [1],
  motion: SHALLOW_MOTION,
};
export const SHALLOW_FEED_REPS = 6;

export const PUSH_UP_CAMERA_Y4M = join(__dirname, ".generated", "mannequin-push-up.y4m");

/**
 * The push-up feed (live-push-up.spec.ts, M4 S4): the push-up mannequin from a low side camera
 * (`feedSourceOf`), 10 s in the starting plank (model download + warm-up; the member starts from
 * the top), then 6 push-ups of 4.4 s (the clip); loop 3 shows an empty room. Ground truth: 5
 * reps, all full depth.
 */
export const PUSH_UP_FEED_PLAN: FeedPlan = {
  exercise: "push_up",
  width: 320,
  height: 240,
  fps: 15,
  leadInMs: 10_000,
  loops: 6,
  hiddenLoops: [3],
};
export const PUSH_UP_FEED_REPS = 5;

// TODO(M5, FR-05; curl tracking deferred by owner decision 2026-12-15, ADR-0015): CURL_CAMERA_Y4M + CURL_FEED_PLAN (+ a `curl` entry in feed-timeline's
// FEED_SOURCES, front or side camera as the catalogue declares) and a `live-curl.spec.ts`.
export const FEEDS = [
  { path: FAKE_CAMERA_Y4M, plan: FEED_PLAN },
  { path: SHALLOW_CAMERA_Y4M, plan: SHALLOW_FEED_PLAN },
  { path: PUSH_UP_CAMERA_Y4M, plan: PUSH_UP_FEED_PLAN },
];
