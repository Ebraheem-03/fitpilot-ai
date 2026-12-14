/**
 * Timeline of a synthetic camera feed (ADR-0010 §8): which moment of the mannequin's squat clip a
 * feed frame shows. Pure, so the same mapping builds the e2e video (fake-camera.ts) and replays a
 * recorded landmark fixture in Vitest (engine/testing/fixture-source.ts).
 *
 * - `full`: the authored clip, looped (standing 0–0.5 s, bottom 2.0–2.4 s, standing again 3.6 s).
 * - `shallow`: a partial squat built from the clip's own descent. It plays standing → `peakMs` of
 *   the clip → back up the same poses, holding at `peakMs`, so every frame is an authored pose
 *   with the feet planted. The default peak is where the lite model measures a knee angle of about
 *   130° on the mannequin (`mannequin_side_lite.landmarks.json`, 1033 ms: 130.6°): deep enough to
 *   count (≤ 140°), shallow enough for `squat.depth.shallow` (> 120°).
 */
export type FeedMotion =
  | { kind: "full" }
  | {
      kind: "shallow";
      /** clip time of the lowest pose */
      peakMs: number;
      /** feed time spent going down (and again coming up) */
      descentMs: number;
      /** feed time held at the lowest pose */
      holdMs: number;
      /** one shallow rep, standing time included */
      loopMs: number;
    };

/** Which exercise's mannequin clip a feed shows; the squat when a plan says nothing. */
export type FeedExercise = "bodyweight_squat" | "push_up";

/** Camera for a feed: side-on at `distance`, `height` above the floor, aimed at `targetHeight`. */
export interface FeedCamera {
  distance: number;
  height: number;
  targetHeight: number;
  /** shifts the camera along the body axis (z), to look at the body a little from the head or feet */
  lateral?: number;
}

export interface FeedSource {
  glb: string;
  camera: FeedCamera;
}

/** The squat camera is the long-standing default (it also frames the capture and bench tools). */
export const STANDING_CAMERA: FeedCamera = { distance: 3.4, height: 1.0, targetHeight: 0.85 };

/**
 * Per exercise: the generated clip (packages/avatar) and the camera that frames it. The push-up
 * body lies along the floor (z, ~1.7 m long, ≤ 0.65 m high), so its camera is low and close: it
 * fills about 70 % of the width of a 4:3 picture instead of a quarter of its height.
 *
 * The push-up camera also sits 0.65 m towards the head (about 13° off dead side-on). Measured
 * with the lite model on this mannequin (320×240): from exactly side-on the elbows' flare makes
 * the bottom read 111–120° at best (the rule needs ≤ 110°) and the left wrist's visibility dips
 * to ~0.5 at the bottom (< 0.6, so a rep is abandoned); 13°–20° off, the bottom reads 85–90°
 * and tracking never drops. Elevating the camera or enlarging the picture did not help. That is
 * a property of this rendered arm, not of the analyzer's thresholds (calibrated on real clips).
 */
const FEED_SOURCES: Record<FeedExercise, FeedSource> = {
  bodyweight_squat: { glb: "/exercises/bodyweight_squat/squat.glb", camera: STANDING_CAMERA },
  push_up: {
    glb: "/exercises/push_up/push_up.glb",
    camera: { distance: 2.7, height: 0.45, targetHeight: 0.3, lateral: 0.65 },
  },
};

export const feedSourceOf = (plan: Pick<FeedPlan, "exercise">): FeedSource =>
  FEED_SOURCES[plan.exercise ?? "bodyweight_squat"];

export interface FeedPlan {
  /** default `bodyweight_squat` */
  exercise?: FeedExercise;
  width: number;
  height: number;
  fps: number;
  /** standing still before the first loop (covers model download + warm-up) */
  leadInMs: number;
  loops: number;
  /** loops that show an empty room */
  hiddenLoops: number[];
  /** default `full` */
  motion?: FeedMotion;
}

/** The clip's standing pose lasts until here; a shallow rep starts its descent from it. */
const CLIP_STAND_MS = 500;

export const SHALLOW_MOTION: Extract<FeedMotion, { kind: "shallow" }> = {
  kind: "shallow",
  peakMs: 1033,
  descentMs: 1000,
  holdMs: 400,
  loopMs: 3500,
};

export function loopMsOf(plan: FeedPlan, clipDurationMs: number): number {
  return plan.motion?.kind === "shallow" ? plan.motion.loopMs : clipDurationMs;
}

export function feedDurationMs(plan: FeedPlan, clipDurationMs: number): number {
  return plan.leadInMs + plan.loops * loopMsOf(plan, clipDurationMs);
}

/** What the feed shows at feed time `tMs`: a clip time, and whether the room is empty. */
export function feedFrameAt(
  plan: FeedPlan,
  clipDurationMs: number,
  tMs: number,
): { clipMs: number; hidden: boolean } {
  const t = tMs - plan.leadInMs;
  if (t < 0) return { clipMs: 0, hidden: false };
  const loopMs = loopMsOf(plan, clipDurationMs);
  const loop = Math.floor(t / loopMs);
  const hidden = plan.hiddenLoops.includes(loop);
  const u = t - loop * loopMs;
  const motion = plan.motion ?? { kind: "full" };
  if (motion.kind === "full") return { clipMs: u % clipDurationMs, hidden };

  const { peakMs, descentMs, holdMs } = motion;
  const down = CLIP_STAND_MS + descentMs;
  const held = down + holdMs;
  const up = held + descentMs;
  const along = (f: number) => CLIP_STAND_MS + (peakMs - CLIP_STAND_MS) * f;
  let clipMs: number;
  if (u < CLIP_STAND_MS) clipMs = u;
  else if (u < down) clipMs = along((u - CLIP_STAND_MS) / descentMs);
  else if (u < held) clipMs = peakMs;
  else if (u < up) clipMs = along(1 - (u - held) / descentMs);
  else clipMs = CLIP_STAND_MS;
  return { clipMs, hidden };
}
