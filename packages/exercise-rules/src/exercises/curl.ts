import type { LandmarkName } from "@fitpilot/exercise-contracts";
import { assessTracking, type LandmarkFrame } from "../core/confidence";
import { jointAngle, type Landmark } from "../core/geometry";
import type { AnalysisResult, CueRule, TrackingReason } from "../core/types";

/** The catalogue's phases for dumbbell_biceps_curl (data/exercise-catalog/dumbbell_biceps_curl.json). */
export type CurlPhase = "start" | "curling" | "top" | "lowering";
type Side = "left" | "right";
type View = "front" | "side";

/**
 * Ruleset for dumbbell_biceps_curl (blueprint §8 rule contract; camera setup per ADR-0015).
 *
 * - View: a phone that stays still (ADR-0015 rule 2), standing, front view (both arms counted)
 *   or side view (the near arm only, ADR-0015 rule 1). Three-quarter views, seated or leaning
 *   set-ups and other arm exercises are refused.
 * - Landmarks: shoulder, elbow, wrist, hip of each measured arm; both shoulders and hips for the
 *   view check. Features: 2D elbow angle shoulder–elbow–wrist (smoothed); elbow drop (how far
 *   the elbow hangs below the shoulder along the torso, × torso length: the upper arm stays by
 *   the side in a curl, and rises in raises, presses and preacher or machine curls); torso tilt
 *   from image vertical (standing upright).
 * - Validity: required landmarks visible ≥ minVisibility, inside the image (top, bottom, left;
 *   the right edge needs the aspect ratio, which only the live engine knows and checks), arm
 *   segments plausible for the torso length.
 * - View check, on time-smoothed shoulder width ÷ torso length (the view's hysteresis):
 *   ≤ maxSideShoulderToTorso is a side view (also when the far shoulder is hidden: fails open,
 *   because a true side view hides it); ≥ minFrontShoulderToTorso and ≤ maxFrontShoulderToTorso
 *   is a front view; between the two is a three-quarter view and above the front band a torso
 *   leaning towards the camera (seated or concentration curls): both unsupported_view.
 * - Side view: only the near arm (higher landmark visibility) is measured; the far arm is never
 *   counted or coached, even when the model reports it above the visibility bar.
 * - Count, per arm: the arm seen straight (≥ straightElbowAngle) in the curl posture, then bent
 *   below extendedElbowAngle, to ≤ countMaxElbowAngle, and back to ≥ extendedElbowAngle after
 *   ≥ minRepMs (after a counted rep the next may start without locking out first), with the
 *   posture held (elbow
 *   drop within [minElbowDrop, maxElbowDrop], torso tilt ≤ maxTorsoTiltDeg; off-posture for more
 *   than maxOffPostureMs abandons the rep). Both arms finishing within mergeMs of each other are
 *   one rep (curling together); alternating arms count each arm's curl. A rep that sees an
 *   unsupported view or loses its arm for > maxGapMs is abandoned, never guessed. An arm whose
 *   very first tracked frame is already bent counts its lowering if it ends at ≥
 *   straightElbowAngle (the labels count a rep whose top and return are visible; its start was
 *   never seen, so the end needs the stronger evidence).
 * - Feedback rules: **none in v1** (counting and refusal only; `cues` is always empty). The one
 *   candidate, a partial-range cue ("bring the weight higher", the labels' `curl.range.partial`),
 *   has no room: on full-range side-view reps judged by eye the full model reads the top at up
 *   to 106° and lite up to 103° (pexels_33515011: camera angle, forearm foreshortening), and
 *   counting needs countMaxElbowAngle 110° to count those reps at all. A cue threshold that stays
 *   quiet on them would sit in a 4° window, and no partial rep exists to calibrate it. Declaring a rule
 *   would also put the curl in the contract's CUE_RULES, which requires the catalogue to list
 *   the curl as camera-tracked; the product doesn't claim that until the owner approves curl
 *   tracking (ADR-0015 amendment). Add a rule with recorded partial reps, as ruleset v2.
 *
 * v1 — fitted 2026-12-14 on data/evaluation-fixtures/vision/dumbbell_biceps_curl (42 Pexels
 * clips: 18 supported with 80 labelled reps, 24 unsupported; labels by eye from contact sheets
 * made before any landmark file was opened, ADR-0015 rules applied). The gate runs on the full
 * model's landmarks (gate.json `runtime_model`), the model this analyzer needs:
 * - full: counting P 0.987 (76/77) / R 0.950 (76/80), refusal 22/24, 0 cues on 80 judged reps
 *   (no rules in v1, so the cue part of the gate is met trivially).
 * - lite (report only): P 1.000 (71/71) / R 0.887 (71/80), refusal 21/24. Lite can't track 6 of
 *   the 80 reps at all (all of pexels_33515010, recall ceiling 0.925) and misses 3 more.
 * Full-model misses: the first rep of pexels_33515007 and two of the dim, waist-cropped
 * pexels_33515010 (the arm never reads straighter than ~142° between reps, so the rep never
 * arms), and pexels_4159059's single rep (the far forearm shows at the top, the shoulders read
 * wider and the view check calls it three-quarter). False count: a near-arm curl at the start of
 * pexels_33515011 that the labels leave out. Leaks: a side-on cable curl (pexels_4367641) and
 * single-arm curls with the body rotating (pexels_6293009).
 * **The pass has no margin and is in-sample.** Recall sits exactly on the 0.95 bar (one more
 * miss fails it) and the thresholds were chosen on these clips. In a one-at-a-time sweep (13
 * thresholds, one step each way), 8 of 26 changes fail the gate on full-model recall
 * (0.875–0.938): minVisibility 0.7, minElbowDrop 0.3, maxElbowDrop 0.65, maxSideShoulderToTorso
 * 0.40, minFrontShoulderToTorso 0.54, extendedElbowAngle 125, smoothingTauMs 100, minRepMs 700;
 * straightElbowAngle 150 fails too (0.912). Lite fails at every setting tried (best 0.90). No
 * held-out set: check on the owner's recordings before trusting it as general.
 */
export interface CurlRuleset {
  readonly version: number;
  readonly minVisibility: number;
  readonly smoothingTauMs: number;
  /**
   * arm seen straight: a rep can only start after the arm was at or above this (hysteresis, and
   * a bent-arm fidget never starts a rep)
   */
  readonly straightElbowAngle: number;
  /** a rep starts when the elbow bends below this, and ends when it opens back past it */
  readonly extendedElbowAngle: number;
  /** at or below this the arm is at the top of the curl (phase only) */
  readonly topElbowAngle: number;
  readonly directionDeadbandDegPerS: number;
  readonly minRepMs: number;
  /** a curl only counts if the elbow bent at least this far */
  readonly countMaxElbowAngle: number;
  /** elbow below the shoulder along the torso, × torso length: the upper arm hangs by the side */
  readonly minElbowDrop: number;
  readonly maxElbowDrop: number;
  /** shoulder–hip line from image vertical: standing upright */
  readonly maxTorsoTiltDeg: number;
  readonly maxOffPostureMs: number;
  /** plausible upper arm and forearm length as a multiple of shoulder–hip length (2D) */
  readonly segmentToTorso: readonly [number, number];
  readonly maxSideShoulderToTorso: number;
  readonly minFrontShoulderToTorso: number;
  readonly maxFrontShoulderToTorso: number;
  readonly viewSmoothingTauMs: number;
  /** two arms finishing within this of each other are one rep */
  readonly mergeMs: number;
  readonly maxGapMs: number;
}

export const CURL_RULESET: CurlRuleset = {
  version: 1,
  minVisibility: 0.6,
  smoothingTauMs: 65,
  straightElbowAngle: 145,
  extendedElbowAngle: 130,
  topElbowAngle: 110,
  directionDeadbandDegPerS: 24,
  minRepMs: 500,
  countMaxElbowAngle: 110,
  minElbowDrop: 0.2,
  maxElbowDrop: 0.75,
  maxTorsoTiltDeg: 15,
  maxOffPostureMs: 300,
  segmentToTorso: [0.15, 1.6] as const,
  maxSideShoulderToTorso: 0.44,
  minFrontShoulderToTorso: 0.5,
  maxFrontShoulderToTorso: 0.75,
  viewSmoothingTauMs: 300,
  mergeMs: 600,
  maxGapMs: 1000,
};

/**
 * The curl's feedback rules: none in ruleset v1 (see CURL_RULESET's notes). Kept as the place a
 * calibrated rule goes, so the analyzer has the same shape as the others.
 */
export const CURL_RULES: readonly CueRule[] = [];

const ARM_LANDMARKS = {
  left: ["left_shoulder", "left_elbow", "left_wrist", "left_hip"],
  right: ["right_shoulder", "right_elbow", "right_wrist", "right_hip"],
} as const satisfies Record<Side, readonly LandmarkName[]>;

interface ArmMeasure {
  elbow: number;
  confidence: number;
  inPosture: boolean;
}

/** One arm's rep state machine. */
class ArmTracker {
  phase: CurlPhase = "start";
  private elbow: number | null = null;
  private prevT: number | null = null;
  private lastReliableT: number | null = null;
  private seen = false;
  private armed = false;
  private repStartedAt: number | null = null;
  /** the smallest (smoothed) elbow angle of the current rep: its top */
  private minElbow = Infinity;
  private offPostureSince: number | null = null;
  /** the rep began before tracking did: its start was never seen */
  private startedUnseen = false;

  constructor(private readonly cfg: CurlRuleset) {}

  get smoothedElbow(): number | null {
    return this.elbow;
  }

  /** Advances the arm by one reliable frame; true when it completes a countable rep. */
  step(m: ArmMeasure, tMs: number): boolean {
    if (this.lastReliableT !== null && tMs - this.lastReliableT > this.cfg.maxGapMs) {
      this.abandon(); // we didn't see the middle of it: don't count it
      this.elbow = null;
      this.prevT = null;
    }
    const firstFrame = !this.seen;
    this.seen = true;
    this.lastReliableT = tMs;

    const dt = this.prevT === null ? 0 : Math.max(1, tMs - this.prevT);
    const prev = this.elbow;
    this.elbow =
      prev === null || dt === 0
        ? m.elbow
        : prev + (1 - Math.exp(-dt / this.cfg.smoothingTauMs)) * (m.elbow - prev);
    this.prevT = tMs;
    const elbow = this.elbow;
    const velocity = prev === null || dt === 0 ? 0 : ((elbow - prev) / dt) * 1000;
    const down = velocity < -this.cfg.directionDeadbandDegPerS; // bending
    const up = velocity > this.cfg.directionDeadbandDegPerS; // straightening

    if (this.phase !== "start") {
      if (!m.inPosture) {
        this.offPostureSince ??= tMs;
        if (tMs - this.offPostureSince > this.cfg.maxOffPostureMs) this.abandon();
      } else {
        this.offPostureSince = null;
      }
    }

    if (firstFrame && m.inPosture && m.elbow < this.cfg.extendedElbowAngle) {
      // tracking starts mid-curl: the lowering is a rep if it completes with a real bend
      this.phase = m.elbow <= this.cfg.topElbowAngle ? "top" : "curling";
      this.repStartedAt = tMs;
      this.startedUnseen = true;
      this.track(elbow);
    }

    let completed = false;
    switch (this.phase) {
      case "start":
        if (m.inPosture && elbow >= this.cfg.straightElbowAngle) this.armed = true;
        else if (this.armed && m.inPosture && elbow < this.cfg.extendedElbowAngle && down) {
          this.phase = "curling";
          this.repStartedAt = tMs;
          this.track(elbow);
        }
        break;
      case "curling":
        this.track(elbow);
        if (elbow <= this.cfg.topElbowAngle) this.phase = "top";
        else if (up) this.phase = "lowering";
        break;
      case "top":
        this.track(elbow);
        if (up) this.phase = "lowering";
        break;
      case "lowering":
        this.track(elbow);
        // a rep whose start was never seen must end with the arm straight: stronger evidence
        if (
          elbow >= (this.startedUnseen ? this.cfg.straightElbowAngle : this.cfg.extendedElbowAngle)
        ) {
          const dur = this.repStartedAt === null ? 0 : tMs - this.repStartedAt;
          completed =
            m.inPosture && dur >= this.cfg.minRepMs && this.minElbow <= this.cfg.countMaxElbowAngle;
          this.abandon();
          // back from a counted curl: the next one may start without the arm locking out first
          this.armed = completed && m.inPosture;
        } else if (down) {
          this.phase = "curling";
        }
        break;
    }
    return completed;
  }

  abandon() {
    this.phase = "start";
    this.armed = false;
    this.repStartedAt = null;
    this.minElbow = Infinity;
    this.offPostureSince = null;
    this.startedUnseen = false;
  }

  reset() {
    this.abandon();
    this.elbow = null;
    this.prevT = null;
    this.lastReliableT = null;
    this.seen = false;
  }

  private track(elbow: number) {
    this.minElbow = Math.min(this.minElbow, elbow);
  }
}

export class CurlAnalyzer {
  private reps = 0;
  private readonly arms: Record<Side, ArmTracker>;
  private lastFinishedAt: Record<Side, number | null> = { left: null, right: null };
  private lastCountedSide: Side | null = null;
  private outOfFrame = false;
  private viewWidth: number | null = null;
  private viewT: number | null = null;

  constructor(private readonly cfg: CurlRuleset = CURL_RULESET) {
    this.arms = { left: new ArmTracker(cfg), right: new ArmTracker(cfg) };
  }

  step(frame: LandmarkFrame, tMs: number): AnalysisResult<CurlPhase> {
    const view = this.view(frame, tMs);
    if (view === null) {
      // a rep with a frame seen from the wrong angle wasn't seen from a supported one
      this.arms.left.abandon();
      this.arms.right.abandon();
      return this.withhold("unsupported_view", 0);
    }

    this.outOfFrame = false;
    let sides: Side[] = ["left", "right"];
    if (view === "side") {
      const near = this.nearSide(frame);
      sides = [near];
      this.arms[near === "left" ? "right" : "left"].abandon(); // the far arm is never counted
    }
    const measured = sides
      .map((side) => [side, this.measureArm(frame, side)] as const)
      .filter((e): e is readonly [Side, ArmMeasure] => e[1] !== null);
    if (measured.length === 0) {
      const best = Math.max(
        assessTracking(frame, ARM_LANDMARKS.left, this.cfg.minVisibility).confidence,
        assessTracking(frame, ARM_LANDMARKS.right, this.cfg.minVisibility).confidence,
      );
      return this.withhold(this.outOfFrame ? "out_of_frame" : "low_visibility", best);
    }

    let repCompleted = false;
    for (const [side, m] of measured) {
      if (!this.arms[side].step(m, tMs)) continue;
      const otherSide: Side = side === "left" ? "right" : "left";
      const otherAt = this.lastFinishedAt[otherSide];
      this.lastFinishedAt[side] = tMs;
      // both arms curling together: one rep, counted when the first arm finishes
      if (otherAt !== null && tMs - otherAt <= this.cfg.mergeMs) continue;
      this.reps += 1;
      this.lastCountedSide = side;
      repCompleted = true;
    }

    const shown = measured.find(([s]) => s === this.lastCountedSide) ?? measured[0]!;
    const elbow = this.arms[shown[0]].smoothedElbow ?? shown[1].elbow;
    return {
      phase: this.arms[shown[0]].phase,
      reps: this.reps,
      repCompleted,
      tracking: {
        reliable: true,
        confidence: Math.max(...measured.map(([, m]) => m.confidence)),
      },
      features: {
        elbow_angle_deg: round(elbow),
        arms_measured: measured.length,
        side_view: view === "side" ? 1 : 0,
      },
      cues: [], // no feedback rules in ruleset v1
    };
  }

  reset(): void {
    this.reps = 0;
    this.arms.left.reset();
    this.arms.right.reset();
    this.lastFinishedAt = { left: null, right: null };
    this.lastCountedSide = null;
    this.outOfFrame = false;
    this.viewWidth = null;
    this.viewT = null;
  }

  /** In a side view, the arm facing the camera: the one the model sees better. */
  private nearSide(frame: LandmarkFrame): Side {
    const vis = (side: Side) =>
      ARM_LANDMARKS[side].reduce((n, name) => n + (frame[name]?.visibility ?? 0), 0);
    return vis("left") >= vis("right") ? "left" : "right";
  }

  private measureArm(frame: LandmarkFrame, side: Side): ArmMeasure | null {
    const quality = assessTracking(frame, ARM_LANDMARKS[side], this.cfg.minVisibility);
    if (!quality.reliable) return null;
    const [shoulder, elbow, wrist, hip] = ARM_LANDMARKS[side].map((n) => frame[n]!) as [
      Landmark,
      Landmark,
      Landmark,
      Landmark,
    ];
    // the model extrapolates cut-off limbs with high "visibility": outside the image is a guess
    if ([shoulder, elbow, wrist, hip].some((p) => p.y < 0 || p.y > 1 || p.x < 0)) {
      this.outOfFrame = true;
      return null;
    }
    const torso = dist(shoulder, hip);
    if (torso < 1e-6) return null;
    const [lo, hi] = this.cfg.segmentToTorso;
    const within = (len: number) => len >= lo * torso && len <= hi * torso;
    if (!within(dist(shoulder, elbow)) || !within(dist(elbow, wrist))) return null;
    const angle = jointAngle(shoulder, elbow, wrist);
    if (angle === null) return null;
    // how far the elbow hangs below the shoulder, along the shoulder → hip axis
    const ax = (hip.x - shoulder.x) / torso;
    const ay = (hip.y - shoulder.y) / torso;
    const drop = ((elbow.x - shoulder.x) * ax + (elbow.y - shoulder.y) * ay) / torso;
    const tilt = this.torsoTilt(frame, shoulder, hip);
    const inPosture =
      drop >= this.cfg.minElbowDrop &&
      drop <= this.cfg.maxElbowDrop &&
      tilt <= this.cfg.maxTorsoTiltDeg;
    return { elbow: angle, confidence: quality.confidence, inPosture };
  }

  /**
   * Torso tilt from image vertical, deg: on the shoulder and hip midpoints when all four are
   * visible (in a front view the shoulders are wider than the hips, so one side's line leans),
   * otherwise on the measured side's shoulder → hip line (a side view hides the far side).
   */
  private torsoTilt(frame: LandmarkFrame, shoulder: Landmark, hip: Landmark): number {
    const { left_shoulder: ls, right_shoulder: rs, left_hip: lh, right_hip: rh } = frame;
    const v = this.cfg.minVisibility;
    let top: { x: number; y: number } = shoulder;
    let bottom: { x: number; y: number } = hip;
    if (
      ls &&
      rs &&
      lh &&
      rh &&
      Math.min(ls.visibility, rs.visibility, lh.visibility, rh.visibility) >= v
    ) {
      top = { x: (ls.x + rs.x) / 2, y: (ls.y + rs.y) / 2 };
      bottom = { x: (lh.x + rh.x) / 2, y: (lh.y + rh.y) / 2 };
    }
    return (Math.atan2(Math.abs(bottom.x - top.x), bottom.y - top.y) * 180) / Math.PI;
  }

  /**
   * The view on time-smoothed shoulder width ÷ torso length; null when unsupported. Fails open to
   * a side view with no evidence (far shoulder below the visibility bar), as a true side view
   * hides it; evidence seen earlier is kept when it disappears.
   */
  private view(frame: LandmarkFrame, tMs: number): View | null {
    const dt = this.viewT === null ? 0 : Math.max(1, tMs - this.viewT);
    this.viewT = tMs;
    const tau = this.cfg.viewSmoothingTauMs;
    const k = dt === 0 || tau <= 0 ? 1 : 1 - Math.exp(-dt / tau);
    const sample = this.shoulderWidthToTorso(frame);
    if (sample !== null) {
      this.viewWidth =
        this.viewWidth === null ? sample : this.viewWidth + k * (sample - this.viewWidth);
    }
    const w = this.viewWidth;
    if (w === null || w <= this.cfg.maxSideShoulderToTorso) return "side";
    if (w >= this.cfg.minFrontShoulderToTorso && w <= this.cfg.maxFrontShoulderToTorso) {
      return "front";
    }
    return null;
  }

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

  private withhold(reason: TrackingReason, confidence: number): AnalysisResult<CurlPhase> {
    // Unreliable: don't advance the state machine, don't emit cues (principles 1, 3).
    return {
      phase: this.lastCountedSide ? this.arms[this.lastCountedSide].phase : "start",
      reps: this.reps,
      repCompleted: false,
      tracking: { reliable: false, confidence, reason },
      features: null,
      cues: [],
    };
  }
}

const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
  Math.hypot(a.x - b.x, a.y - b.y);
const round = (n: number) => Math.round(n * 10) / 10;
