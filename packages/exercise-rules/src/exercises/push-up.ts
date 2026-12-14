import type { LandmarkName } from "@fitpilot/exercise-contracts";
import { assessTracking, type LandmarkFrame } from "../core/confidence";
import { jointAngle, type Landmark } from "../core/geometry";
import type { AnalysisResult, CueRule, FeedbackCue, TrackingReason } from "../core/types";

/** The catalogue's phases for push_up (data/exercise-catalog/push_up.json). */
export type PushUpPhase = "top" | "lowering" | "bottom" | "pressing";
type Side = "left" | "right";

/**
 * Ruleset for push_up (blueprint §8 rule contract).
 *
 * - View: side-on, whole body in frame, a floor push-up (hands and toes on the floor; push-up
 *   handles are fine). Either side may face the camera. Incline, decline and knee push-ups are
 *   out of scope (the catalogue describes a high plank).
 * - Landmarks: shoulder, elbow, wrist, hip, knee, ankle of the measured side (both shoulders and
 *   hips for the view check). Features: 2D elbow angle shoulder–elbow–wrist, smoothed; hip sag
 *   (signed deviation of the hip from the shoulder–ankle line); body tilt, body line and knee
 *   angle for the plank posture; wrist travel.
 * - Validity: required landmarks visible ≥ minVisibility, inside the image (top, bottom, left;
 *   the right edge needs the aspect ratio, which only the live engine knows and checks), arm
 *   segments plausible for the torso length.
 * - Withhold: no usable side; out of frame; facing the camera or turned towards it, judged on
 *   time-smoothed evidence (shoulder width ÷ torso > maxShoulderToTorso, or yaw from depth <
 *   minYawDeg); a rep that sees an unsupported view, loses tracking for > maxGapMs or leaves the
 *   plank for > maxOffPlankMs is abandoned, never guessed.
 * - Count (elbow angle plus body-line check): arms seen extended (≥ topElbowAngle) in a plank,
 *   then down and back to ≥ topElbowAngle after ≥ minRepMs, with the elbow at ≤
 *   countMaxElbowAngle somewhere, the plank held (tilt ≤ maxBodyTiltDeg, shoulder–hip–ankle ≥
 *   minBodyLineDeg, knees ≥ minKneeAngleDeg, wrists below shoulders) and the hand planted (≤
 *   maxHandDriftToTorso). A set that starts on the way down or at the bottom on the very first
 *   tracked frame counts its press back up (the fixture labels count a rep whose bottom and
 *   return are visible); a rep lost mid-set is never resumed.
 *   Note for live use (M4 S4): on a camera feed this means the first rep can be counted
 *   without its descent ever being seen, if the member is already low when tracking starts.
 *   That is the labels' definition of a rep, kept on purpose; the live page should start the
 *   analyzer when the member is in position, or say that the first rep may count from the
 *   bottom.
 * - Rule push_up.depth.shallow (priority 1): on a counted rep, the bottom reads above
 *   shallowElbowAngle on both estimates: the smoothed minimum (which lags on a short, fast
 *   bottom) and the lowest median of `bottomMedianFrames` raw frames (which ignores a single
 *   glitched frame and needs that many frames to exist) → "Try lowering your chest a little
 *   further if it feels comfortable." (push_up_depth_shallow_v1). Measurements:
 *   min_elbow_angle_deg, the lower of the two estimates. Can only fire between
 *   shallowElbowAngle and countMaxElbowAngle (a shallower dip isn't counted at all).
 *   _Tuned and uncalibrated._ 100° was not derived from shallow reps, because there are none:
 *   it was moved from 110° to fit under countMaxElbowAngle, which the burpee clip set. On the
 *   57 labelled full-depth reps the judged bottom is 43–91° (lite), so the margin to the
 *   deepest one is ~9°. Within a bottom the lite model jitters little (median 0.5°, p90 1.8°
 *   frame to frame), but the full model reads two of the same reps at 96.7° and 97.4°: the
 *   model alone moves a bottom by ~7°, and camera angle and arm foreshortening can move it
 *   more. So a real full-depth rep can still be told to go lower. The gate shows the rule
 *   stays quiet on 57 judged reps, never that it fires; calibrate on recorded shallow reps.
 * - Rule push_up.hips.sag (priority 2): on a counted rep, the largest smoothed hip sag >
 *   maxHipSagDeg → "Try keeping your hips in line with your shoulders and heels."
 *   (push_up_hips_sag_v1). Measurements: hip_sag_deg. Only a sag counts (hips below the line);
 *   raised hips are a pike, not a sag. Withheld with any withhold condition above or when the
 *   rep isn't counted. Assumes an upright camera: a rolled camera tilts the line.
 *   _Uncalibrated._ 25° is a starting point: reps judged straight by eye measured up to 16.6°
 *   (lite), so no judged rep triggers it, and no clip has a sagging rep to show that it fires.
 *
 * v1 — calibrated 2026-12-14 on data/evaluation-fixtures/vision/push_up: 53 Pexels clips (12
 * supported side views with 57 reps, 41 unsupported), lite model, labels by eye from 150 ms
 * contact sheets made before any landmark file was opened. Starting values (guesses) scored
 * P 1.00 / R 0.75 (43/57) and refused 35/41. What changed and why:
 * - segmentToTorso lower bound 0.3 → 0.15: with the elbows flared the upper arm points at the
 *   camera and measures 0.26 × torso at the bottom (two reps lost).
 * - countMaxElbowAngle 120 → 110: burpees (an unsupported clip) dipped to ~118°; real reps reach
 *   44–94°.
 * - a rep starts only after the arms were seen extended (hysteresis), and a rep that sees an
 *   unsupported view is abandoned: refusal leaks 7 → 4 clips.
 * - hands-planted check on the wrist only: real wrists moved ≤ 0.09 × torso, while one clip's
 *   ankle estimate jumped 1.2–1.5 × torso near the image edge (4 reps lost to the ankle).
 * - view on time-smoothed evidence, maxShoulderToTorso 0.62: two side views filmed slightly
 *   from the front measure 0.50–0.53 (median), clear three-quarter views 0.7–1.0.
 * Result: counting P 0.98 (56/57) / R 0.98 (56/57); refusal 36/41 (88%); 0 cues on 104 judged
 * reps: 57 for push_up.depth.shallow and 47 for push_up.hips.sag. The sag rule alone is under
 * the gate's 50-rep minimum; it passes only because the gate pools judged reps across rules
 * (`min_judged_negatives`), as it does for the squat. Treat the sag evidence as thinner than
 * the total suggests. The miss is the first rep after a hands-walk set-up; the false count is a fourth rep the
 * labels leave out because the clip ends as the arms straighten. The 5 leaks: a ~40° view
 * whose landmark evidence overlaps the oblique side views (9 counts), a stability-ball decline
 * that looks like a floor push-up in 2D (4), a handheld clip labelled three-quarter that the
 * landmarks read as side-on (2), a decline on a bed (1), and a close-up cut at the right image
 * edge (1, which the live engine refuses). Full model (report only): 55/57 counted, 6 leaks.
 * One-at-a-time sensitivity: most thresholds can move ±10–20 % without changing the result;
 * view smoothing < 250 ms, maxShoulderToTorso < 0.6, minYawDeg 70 or maxHandDriftToTorso 0.2
 * each lose 2–5 reps. No held-out set yet: re-check on the next recordings before trusting
 * these as general.
 */
export interface PushUpRuleset {
  readonly version: number;
  readonly minVisibility: number;
  readonly smoothingTauMs: number;
  /** hysteresis band on the elbow angle: above top = arms extended, at or below bottom = bottom */
  readonly topElbowAngle: number;
  readonly bottomElbowAngle: number;
  readonly directionDeadbandDegPerS: number;
  readonly minRepMs: number;
  /** a dip only counts if the elbow bent at least this far */
  readonly countMaxElbowAngle: number;
  /** plank posture (body-line check): shoulder–ankle line within this of horizontal */
  readonly maxBodyTiltDeg: number;
  /** plank posture: shoulder–hip–ankle angle at least this (straight body = 180) */
  readonly minBodyLineDeg: number;
  /** plank posture: hip–knee–ankle at least this (legs straight; knee push-ups aren't supported) */
  readonly minKneeAngleDeg: number;
  /**
   * hands stay planted: a wrist that travels more than this × torso length during the rep means
   * walking or crawling, not pushing (the ankle isn't used: its estimate jumps at the image edge)
   */
  readonly maxHandDriftToTorso: number;
  /** out of the plank posture for longer than this mid-rep abandons the rep (glitch tolerance) */
  readonly maxOffPlankMs: number;
  /** plausible upper arm and forearm length as a multiple of shoulder–hip length (2D) */
  readonly segmentToTorso: readonly [number, number];
  /** shoulder width above this × torso length ⇒ facing the camera */
  readonly maxShoulderToTorso: number;
  /** body rotation from the camera axis (z depth of shoulders and hips); below ⇒ not side-on */
  readonly minYawDeg: number;
  /** EMA time constant for the view evidence (shoulder width, yaw): the view's hysteresis */
  readonly viewSmoothingTauMs: number;
  readonly maxGapMs: number;
  /**
   * depth cue: the rep's bottom must read above this on both estimates (smoothed minimum and the
   * minimum of a running median over `bottomMedianFrames` raw frames). Tuned, uncalibrated.
   */
  readonly shallowElbowAngle: number;
  /** raw frames in the running median that judges the bottom for the depth cue (odd, ≥ 3) */
  readonly bottomMedianFrames: number;
  /** hip-sag cue: hips this far below the shoulder–ankle line, deg (uncalibrated) */
  readonly maxHipSagDeg: number;
}

export const PUSH_UP_RULESET: PushUpRuleset = {
  version: 1,
  minVisibility: 0.6,
  smoothingTauMs: 65,
  topElbowAngle: 135,
  bottomElbowAngle: 110,
  directionDeadbandDegPerS: 24,
  minRepMs: 500,
  countMaxElbowAngle: 110,
  maxBodyTiltDeg: 35,
  minBodyLineDeg: 140,
  minKneeAngleDeg: 140,
  maxHandDriftToTorso: 0.3,
  maxOffPlankMs: 300,
  segmentToTorso: [0.15, 1.6] as const,
  maxShoulderToTorso: 0.62,
  minYawDeg: 65,
  viewSmoothingTauMs: 300,
  maxGapMs: 1000,
  /** _tuned, uncalibrated_: no shallow rep in the fixtures (see the rule notes above) */
  shallowElbowAngle: 100,
  bottomMedianFrames: 3,
  /** _uncalibrated_: no sagging rep in the fixtures (see the rule notes above) */
  maxHipSagDeg: 25,
};

/** The push-up's feedback rules (blueprint §8 rule contract); cues are built from these. */
export const PUSH_UP_RULES = [
  {
    rule_id: "push_up.depth.shallow",
    message_id: "push_up_depth_shallow_v1",
    priority: 1,
    message: "Try lowering your chest a little further if it feels comfortable.",
    explanation:
      "At the lowest point of that rep your elbows stayed fairly straight, so it was a shallow " +
      "push-up. The camera estimates the angle at your elbow, between your upper arm and your " +
      "forearm, on the side facing it. Going lower is optional: only go as far as feels " +
      "comfortable for you.",
    measurements: {
      min_elbow_angle_deg: { label: "Smallest elbow angle in the rep", unit: "deg" },
    },
  },
  {
    rule_id: "push_up.hips.sag",
    message_id: "push_up_hips_sag_v1",
    priority: 2,
    message: "Try keeping your hips in line with your shoulders and heels.",
    explanation:
      "During that rep your hips dropped below the line from your shoulders to your ankles. " +
      "The camera compares where your hip is with that line, on the side facing it. Bodies and " +
      "camera angles differ, so treat this as a suggestion: tightening your stomach a little " +
      "may help keep the line straight, if it feels natural.",
    measurements: {
      hip_sag_deg: { label: "How far the hips dropped below the body line", unit: "deg" },
    },
  },
] as const satisfies readonly CueRule[];

type PushUpRuleId = (typeof PUSH_UP_RULES)[number]["rule_id"];

function cueFor(
  ruleId: PushUpRuleId,
  version: number,
  measurements: Record<string, number>,
): FeedbackCue {
  const r: CueRule = PUSH_UP_RULES.find((rule) => rule.rule_id === ruleId)!;
  return {
    rule_id: r.rule_id,
    ruleset_version: version,
    message_id: r.message_id,
    message: r.message,
    measurements,
    priority: r.priority,
  };
}

const SIDE_LANDMARKS = {
  left: ["left_shoulder", "left_elbow", "left_wrist", "left_hip", "left_knee", "left_ankle"],
  right: ["right_shoulder", "right_elbow", "right_wrist", "right_hip", "right_knee", "right_ankle"],
} as const satisfies Record<Side, readonly LandmarkName[]>;

interface SideMeasure {
  side: Side;
  elbow: number;
  confidence: number;
  /** + hips below the shoulder–ankle line (sag), − above it (pike), deg */
  sag: number;
  inPlank: boolean;
  wrist: { x: number; y: number };
  torso: number;
}

export class PushUpAnalyzer {
  private phase: PushUpPhase = "top";
  private reps = 0;
  private side: Side | null = null;
  private elbow: number | null = null;
  private sag: number | null = null;
  private prevT: number | null = null;
  private lastReliableT: number | null = null;
  private outOfFrame = false;
  private repStartedAt: number | null = null;
  private minElbowThisRep = Infinity;
  /** the rep's last raw elbow angles, and the lowest running median of them (depth cue) */
  private rawElbows: number[] = [];
  private minMedianElbowThisRep = Infinity;
  private maxSagThisRep = -Infinity;
  /** where the hand was when the rep started, and the furthest it moved since (torso lengths) */
  private hand: { x: number; y: number } | null = null;
  private handDrift = 0;
  /**
   * A rep may only start after the arms were seen extended (elbow ≥ top) in a plank since the
   * last rep ended or was abandoned: hysteresis, so wobbling at the bottom never starts a rep.
   */
  private armed = false;
  /** when the current rep left the plank posture (null while in it) */
  private offPlankSince: number | null = null;
  /** smoothed view evidence (see unsupportedView) */
  private viewWidth: number | null = null;
  private viewYaw: number | null = null;
  private viewT: number | null = null;

  constructor(private readonly cfg: PushUpRuleset = PUSH_UP_RULESET) {}

  step(frame: LandmarkFrame, tMs: number): AnalysisResult<PushUpPhase> {
    if (this.unsupportedView(frame, tMs)) {
      // a rep with a frame seen from the wrong angle wasn't seen side-on: never count it
      this.abandonRep();
      return this.withhold("unsupported_view", 0);
    }

    const m = this.measure(frame);
    if (!m) {
      const best = Math.max(
        assessTracking(frame, SIDE_LANDMARKS.left, this.cfg.minVisibility).confidence,
        assessTracking(frame, SIDE_LANDMARKS.right, this.cfg.minVisibility).confidence,
      );
      return this.withhold(this.outOfFrame ? "out_of_frame" : "low_visibility", best);
    }

    if (this.lastReliableT !== null && tMs - this.lastReliableT > this.cfg.maxGapMs) {
      this.abandonRep(); // we didn't see the middle of it: don't count it
      this.elbow = null;
      this.sag = null;
      this.prevT = null;
    }
    const firstFrame = this.lastReliableT === null;
    this.lastReliableT = tMs;

    const dt = this.prevT === null ? 0 : Math.max(1, tMs - this.prevT);
    const smooth = (prior: number | null, sample: number) =>
      prior === null || dt === 0
        ? sample
        : prior + (1 - Math.exp(-dt / this.cfg.smoothingTauMs)) * (sample - prior);
    const prev = this.elbow;
    this.elbow = smooth(prev, m.elbow);
    this.sag = smooth(this.sag, m.sag);
    this.prevT = tMs;
    const elbow = this.elbow;
    const velocity = prev === null || dt === 0 ? 0 : ((elbow - prev) / dt) * 1000;
    const down = velocity < -this.cfg.directionDeadbandDegPerS;
    const up = velocity > this.cfg.directionDeadbandDegPerS;

    let repCompleted = false;
    const cues: FeedbackCue[] = [];

    if (this.phase !== "top") {
      if (!m.inPlank) {
        // left the plank mid-rep (stood up, dropped to the knees) for longer than a landmark
        // glitch lasts: not a push-up
        this.offPlankSince ??= tMs;
        if (tMs - this.offPlankSince > this.cfg.maxOffPlankMs) this.abandonRep();
      } else {
        this.offPlankSince = null;
      }
      if (m.inPlank && this.hand && m.torso > 1e-6) {
        this.handDrift = Math.max(this.handDrift, dist(m.wrist, this.hand) / m.torso);
      }
    }

    if (firstFrame && m.inPlank && m.elbow < this.cfg.topElbowAngle) {
      // tracking starts with the person already on the way down or at the bottom: the press
      // back up is a rep if it completes with real depth (the fixture labels count a rep whose
      // bottom and return are visible). Only on the first tracked frame of the analyzer's life
      // (or after reset): a rep lost to a long gap is never resumed.
      this.phase = m.elbow <= this.cfg.bottomElbowAngle ? "bottom" : "lowering";
      this.repStartedAt = tMs;
      this.hand = m.wrist;
      this.handDrift = 0;
      this.track(m.elbow, m.elbow);
    }

    switch (this.phase) {
      case "top":
        if (m.inPlank && elbow >= this.cfg.topElbowAngle) this.armed = true;
        else if (this.armed && m.inPlank && elbow < this.cfg.topElbowAngle && down) {
          this.phase = "lowering";
          this.repStartedAt = tMs;
          this.hand = m.wrist;
          this.handDrift = 0;
          this.track(elbow, m.elbow);
        }
        break;
      case "lowering":
        this.track(elbow, m.elbow);
        if (elbow <= this.cfg.bottomElbowAngle) this.phase = "bottom";
        else if (up) this.phase = "pressing"; // turned early
        break;
      case "bottom":
        this.track(elbow, m.elbow);
        if (up) this.phase = "pressing";
        break;
      case "pressing":
        this.track(elbow, m.elbow);
        if (elbow >= this.cfg.topElbowAngle) {
          const dur = this.repStartedAt === null ? 0 : tMs - this.repStartedAt;
          if (
            m.inPlank &&
            dur >= this.cfg.minRepMs &&
            this.minElbowThisRep <= this.cfg.countMaxElbowAngle &&
            this.handDrift <= this.cfg.maxHandDriftToTorso
          ) {
            this.reps += 1;
            repCompleted = true;
            cues.push(...this.evaluateRep());
          }
          this.abandonRep();
        } else if (down) {
          this.phase = "lowering";
        }
        break;
    }

    return {
      phase: this.phase,
      reps: this.reps,
      repCompleted,
      tracking: { reliable: true, confidence: m.confidence },
      features: {
        elbow_angle_deg: round(elbow),
        hip_sag_deg: round(this.sag),
        in_plank: m.inPlank ? 1 : 0,
        side: m.side === "left" ? 0 : 1,
      },
      cues,
    };
  }

  reset(): void {
    this.phase = "top";
    this.reps = 0;
    this.side = null;
    this.elbow = null;
    this.sag = null;
    this.prevT = null;
    this.lastReliableT = null;
    this.outOfFrame = false;
    this.viewWidth = null;
    this.viewYaw = null;
    this.viewT = null;
    this.abandonRep();
  }

  /** `elbow` is the smoothed angle, `raw` this frame's measurement */
  private track(elbow: number, raw: number) {
    this.minElbowThisRep = Math.min(this.minElbowThisRep, elbow);
    const n = this.cfg.bottomMedianFrames;
    this.rawElbows.push(raw);
    if (this.rawElbows.length > n) this.rawElbows.shift();
    if (this.rawElbows.length === n) {
      this.minMedianElbowThisRep = Math.min(this.minMedianElbowThisRep, median(this.rawElbows));
    }
    if (this.sag !== null) this.maxSagThisRep = Math.max(this.maxSagThisRep, this.sag);
  }

  /** Stage 4: the versioned rules, on a counted rep only. */
  private evaluateRep(): FeedbackCue[] {
    const v = this.cfg.version;
    const cues: FeedbackCue[] = [];
    // Shallow only on evidence that holds up: the smoothed minimum (which lags on a short,
    // fast bottom) and the lowest median of `bottomMedianFrames` raw frames (which ignores a
    // single glitched frame) must both read above the threshold, and the median needs that many
    // frames at all. The cue reports the lower of the two, so its number is never above what
    // either estimate saw.
    const bottom = Math.min(this.minElbowThisRep, this.minMedianElbowThisRep);
    if (Number.isFinite(this.minMedianElbowThisRep) && bottom > this.cfg.shallowElbowAngle) {
      cues.push(cueFor("push_up.depth.shallow", v, { min_elbow_angle_deg: round(bottom) }));
    }
    if (this.maxSagThisRep > this.cfg.maxHipSagDeg) {
      cues.push(cueFor("push_up.hips.sag", v, { hip_sag_deg: round(this.maxSagThisRep) }));
    }
    return cues;
  }

  private abandonRep() {
    this.phase = "top";
    this.armed = false;
    this.repStartedAt = null;
    this.minElbowThisRep = Infinity;
    this.rawElbows = [];
    this.minMedianElbowThisRep = Infinity;
    this.maxSagThisRep = -Infinity;
    this.hand = null;
    this.handDrift = 0;
    this.offPlankSince = null;
  }

  /** Keeps the current side while it stays usable, so the angle doesn't hop between arms. */
  private measure(frame: LandmarkFrame): SideMeasure | null {
    this.outOfFrame = false;
    const order: Side[] = this.side ? [this.side, other(this.side)] : ["left", "right"];
    const candidates = order
      .map((side) => this.measureSide(frame, side))
      .filter((m): m is SideMeasure => m !== null);
    if (candidates.length === 0) return null;
    const keep = candidates.find((c) => c.side === this.side);
    const chosen = keep ?? candidates.reduce((a, b) => (b.confidence > a.confidence ? b : a));
    if (chosen.side !== this.side && this.side !== null) {
      this.elbow = null; // a different arm: restart smoothing, keep the phase
      this.sag = null;
      if (this.hand) this.hand = chosen.wrist; // measure drift from the new hand
    }
    this.side = chosen.side;
    return chosen;
  }

  private measureSide(frame: LandmarkFrame, side: Side): SideMeasure | null {
    const quality = assessTracking(frame, SIDE_LANDMARKS[side], this.cfg.minVisibility);
    if (!quality.reliable) return null;
    const [shoulder, elbow, wrist, hip, knee, ankle] = SIDE_LANDMARKS[side].map(
      (n) => frame[n]!,
    ) as [Landmark, Landmark, Landmark, Landmark, Landmark, Landmark];
    // the model extrapolates cut-off limbs with high "visibility": outside the image is a guess
    if ([shoulder, elbow, wrist, hip, knee, ankle].some((p) => p.y < 0 || p.y > 1 || p.x < 0)) {
      this.outOfFrame = true;
      return null;
    }
    const torso = dist(shoulder, hip);
    if (torso < 1e-6) return null;
    const [lo, hi] = this.cfg.segmentToTorso;
    const within = (len: number) => len >= lo * torso && len <= hi * torso;
    if (!within(dist(shoulder, elbow)) || !within(dist(elbow, wrist))) return null;
    const elbowAngle = jointAngle(shoulder, elbow, wrist);
    const line = jointAngle(shoulder, hip, ankle);
    const kneeAngle = jointAngle(hip, knee, ankle);
    if (elbowAngle === null || line === null || kneeAngle === null) return null;

    // hip below the straight shoulder–ankle line (image y grows downwards) ⇒ sag
    const along = (hip.x - shoulder.x) / (ankle.x - shoulder.x || 1e-9);
    const lineY = shoulder.y + along * (ankle.y - shoulder.y);
    const sag = (hip.y > lineY ? 1 : -1) * (180 - line);
    const tilt =
      (Math.atan2(Math.abs(ankle.y - shoulder.y), Math.abs(ankle.x - shoulder.x)) * 180) / Math.PI;
    const inPlank =
      tilt <= this.cfg.maxBodyTiltDeg &&
      line >= this.cfg.minBodyLineDeg &&
      kneeAngle >= this.cfg.minKneeAngleDeg &&
      wrist.y > shoulder.y;
    return {
      side,
      elbow: elbowAngle,
      confidence: quality.confidence,
      sag,
      inPlank,
      wrist: { x: wrist.x, y: wrist.y },
      torso,
    };
  }

  /**
   * The view check, on time-smoothed evidence: shoulder width against torso length (facing the
   * camera) and yaw from depth (turned towards it). Smoothing is the view's hysteresis: one
   * glitched landmark doesn't flip a side view to unsupported, while a camera that really looks
   * from the front or at three-quarters keeps the evidence over the limit and is refused.
   *
   * Fails open: with no evidence at all (far shoulder below the visibility bar and no depth from
   * the model) the view counts as supported, because a true side view hides the far shoulder.
   * Evidence seen earlier is kept, not forgotten, when it disappears. Both are pinned in tests.
   */
  private unsupportedView(frame: LandmarkFrame, tMs: number): boolean {
    const dt = this.viewT === null ? 0 : Math.max(1, tMs - this.viewT);
    this.viewT = tMs;
    const tau = this.cfg.viewSmoothingTauMs;
    const k = dt === 0 || tau <= 0 ? 1 : 1 - Math.exp(-dt / tau);
    const ease = (prior: number | null, sample: number | null) =>
      sample === null ? prior : prior === null ? sample : prior + k * (sample - prior);
    this.viewWidth = ease(this.viewWidth, this.shoulderWidthToTorso(frame));
    this.viewYaw = ease(this.viewYaw, this.yawDeg(frame));
    return (
      (this.viewWidth !== null && this.viewWidth > this.cfg.maxShoulderToTorso) ||
      (this.viewYaw !== null && this.viewYaw < this.cfg.minYawDeg)
    );
  }

  /** Shoulder width ÷ torso length; null without evidence (a side view hides the far shoulder). */
  private shoulderWidthToTorso(frame: LandmarkFrame): number | null {
    const { left_shoulder: ls, right_shoulder: rs, left_hip: lh, right_hip: rh } = frame;
    const v = this.cfg.minVisibility;
    if (!ls || !rs || !lh || !rh || Math.min(ls.visibility, rs.visibility) < v) return null;
    const torso = Math.hypot(
      (ls.x + rs.x) / 2 - (lh.x + rh.x) / 2,
      (ls.y + rs.y) / 2 - (lh.y + rh.y) / 2,
    );
    return torso < 1e-6 ? null : Math.abs(ls.x - rs.x) / torso;
  }

  /**
   * Yaw from depth: side-on puts the left/right pairs one behind the other (large Δz, small Δx);
   * facing the camera puts them side by side. Null when the model gives no depth.
   */
  private yawDeg(frame: LandmarkFrame): number | null {
    const yaws: number[] = [];
    for (const [l, r] of [
      [frame.left_shoulder, frame.right_shoulder],
      [frame.left_hip, frame.right_hip],
    ] as const) {
      if (l?.z === undefined || r?.z === undefined) continue;
      const dx = Math.abs(l.x - r.x);
      const dz = Math.abs(l.z - r.z);
      if (Math.hypot(dx, dz) < 1e-3) continue;
      yaws.push((Math.atan2(dz, dx) * 180) / Math.PI);
    }
    return yaws.length === 0 ? null : yaws.reduce((a, b) => a + b, 0) / yaws.length;
  }

  private withhold(reason: TrackingReason, confidence: number): AnalysisResult<PushUpPhase> {
    // Unreliable: don't advance the state machine, don't emit cues (principles 1, 3).
    return {
      phase: this.phase,
      reps: this.reps,
      repCompleted: false,
      tracking: { reliable: false, confidence, reason },
      features: null,
      cues: [],
    };
  }
}

const other = (s: Side): Side => (s === "left" ? "right" : "left");
const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
  Math.hypot(a.x - b.x, a.y - b.y);
const round = (n: number) => Math.round(n * 10) / 10;
const median = (xs: readonly number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid]! : (s[mid - 1]! + s[mid]!) / 2;
};
