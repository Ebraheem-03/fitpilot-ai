import { readFileSync } from "node:fs";
import { join } from "node:path";
import { CUE_RULES, isTracked } from "@fitpilot/exercise-contracts";
import { describe, expect, it } from "vitest";
import {
  CURL_RULES,
  CURL_RULESET,
  CurlAnalyzer,
  type LandmarkFrame,
  RULES_BY_EXERCISE,
} from "../src";

/**
 * Synthetic dumbbell-curl frames (image-height units, y grows downwards). The upper arms hang
 * from the shoulders; each elbow angle sets where the wrist is. These prove the state machine and
 * the rules; the annotated recordings in data/evaluation-fixtures/vision/dumbbell_biceps_curl are
 * the evidence that it works on people (FR-05).
 */
type ArmAngle = number | null; // elbow angle, or null = not visible
interface Pose {
  left?: ArmAngle;
  right?: ArmAngle;
  /** front: both shoulders spread; side: right side hidden behind the left; three_quarter */
  view?: "front" | "side" | "three_quarter";
  /** elbow height below the shoulder, × torso (0.67 hangs by the side; ~0 = raised to the side) */
  drop?: number;
  /** torso lean from vertical (deg), e.g. a seated concentration curl */
  lean?: number;
  visibility?: number;
  /** visibility the model gives the far arm in a side view (it sits behind the body) */
  farVisibility?: number;
}

const TORSO = 0.3;
const UPPER = 0.2;
const FORE = 0.18;
const HALF_WIDTH = { front: 0.1, three_quarter: 0.07, side: 0.01 } as const;

function frame(p: Pose): LandmarkFrame {
  const view = p.view ?? "front";
  const v = p.visibility ?? 0.95;
  const lean = ((p.lean ?? 0) * Math.PI) / 180;
  const f: LandmarkFrame = {};
  const hipY = 0.65;
  for (const side of ["left", "right"] as const) {
    const sign = side === "left" ? -1 : 1;
    const hip = { x: 0.5 + sign * 0.05, y: hipY };
    const shoulder = {
      x: 0.5 + sign * HALF_WIDTH[view] + TORSO * Math.sin(lean),
      y: hipY - TORSO * Math.cos(lean),
    };
    const drop = p.drop ?? 0.67;
    // elbow: `drop` torso lengths below the shoulder, the rest of the upper arm out to the side
    const down = drop * TORSO;
    const out = Math.sqrt(Math.max(0, UPPER * UPPER - down * down));
    const elbow = { x: shoulder.x + sign * out, y: shoulder.y + down };
    const angle = p[side];
    const far = view === "side" && side === "right";
    const vis = far ? (p.farVisibility ?? 0.3) : v;
    const rad = ((angle ?? 170) * Math.PI) / 180;
    // the forearm makes `angle` with the elbow → shoulder direction
    const ux = (shoulder.x - elbow.x) / UPPER;
    const uy = (shoulder.y - elbow.y) / UPPER;
    const c = Math.cos(rad);
    const s = Math.sin(rad) * -sign;
    const wrist = { x: elbow.x + FORE * (ux * c - uy * s), y: elbow.y + FORE * (ux * s + uy * c) };
    const z = far ? 0.3 : 0;
    const lm = (q: { x: number; y: number }, visibility: number) => ({ ...q, z, visibility });
    f[`${side}_hip`] = lm(hip, vis);
    f[`${side}_shoulder`] = lm(shoulder, vis);
    f[`${side}_elbow`] = lm(elbow, angle === null ? 0.1 : vis);
    f[`${side}_wrist`] = lm(wrist, angle === null ? 0.1 : vis);
  }
  return f;
}

/** Interpolated elbow-angle keyframes [tMs, left, right] → one frame per 33 ms. */
function play(
  analyzer: CurlAnalyzer,
  keys: [number, ArmAngle, ArmAngle][],
  base: Omit<Pose, "left" | "right"> = {},
  startMs = 0,
) {
  const results = [];
  const lerp = (a: ArmAngle, b: ArmAngle, k: number) =>
    a === null || b === null ? a : a + (b - a) * k;
  for (let i = 0; i + 1 < keys.length; i++) {
    const [t0, l0, r0] = keys[i]!;
    const [t1, l1, r1] = keys[i + 1]!;
    for (let t = t0; t < t1; t += 33) {
      const k = (t - t0) / (t1 - t0);
      results.push(
        analyzer.step(
          frame({ ...base, left: lerp(l0, l1, k), right: lerp(r0, r1, k) }),
          startMs + t,
        ),
      );
    }
  }
  return results;
}

/** One curl of both arms together (ms): straight → top at 700 → straight at 1500, then hold. */
const together: [number, ArmAngle, ArmAngle][] = [
  [0, 170, 170],
  [300, 170, 170],
  [1000, 40, 40],
  [1800, 170, 170],
  [2400, 170, 170],
];

/** Alternating: left curls, then right curls. */
const alternating: [number, ArmAngle, ArmAngle][] = [
  [0, 170, 170],
  [300, 170, 170],
  [1000, 40, 170],
  [1800, 170, 170],
  [2500, 170, 40],
  [3300, 170, 170],
  [3900, 170, 170],
];

const reps = (rs: { reps: number }[]) => rs.at(-1)!.reps;

describe("CurlAnalyzer (FR-05)", () => {
  it("counts a front-view curl of both arms together once", () => {
    const rs = play(new CurlAnalyzer(), together);
    expect(reps(rs)).toBe(1);
    expect(rs.filter((r) => r.repCompleted)).toHaveLength(1);
    expect(rs.every((r) => r.tracking.reliable)).toBe(true);
  });

  it("counts each arm's curl when the arms alternate (front view)", () => {
    expect(reps(play(new CurlAnalyzer(), alternating))).toBe(2);
  });

  it("goes through the catalogue's phases", () => {
    const phases = new Set(play(new CurlAnalyzer(), together).map((r) => r.phase));
    expect([...phases].sort()).toEqual(["curling", "lowering", "start", "top"]);
  });

  it("side view: counts the near arm and never the far arm, even when the model reports it", () => {
    // ADR-0015 rule 1: the far arm sits behind the body; its reps are not trackable
    const a = new CurlAnalyzer();
    expect(reps(play(a, together, { view: "side" }))).toBe(1);
    const far = new CurlAnalyzer();
    const farOnly: [number, ArmAngle, ArmAngle][] = [
      [0, 170, 170],
      [300, 170, 170],
      [1000, 170, 40],
      [1800, 170, 170],
      [2400, 170, 170],
    ];
    expect(reps(play(far, farOnly, { view: "side", farVisibility: 0.7 }))).toBe(0);
  });

  it("refuses a three-quarter view (unsupported_view, nothing counted)", () => {
    const rs = play(new CurlAnalyzer(), together, { view: "three_quarter" });
    expect(reps(rs)).toBe(0);
    expect(rs.at(-1)!.tracking).toMatchObject({ reliable: false, reason: "unsupported_view" });
    expect(rs.every((r) => r.features === null && r.cues.length === 0)).toBe(true);
  });

  it("does not count a lateral raise with bent elbows (upper arm raised, not by the side)", () => {
    expect(reps(play(new CurlAnalyzer(), together, { drop: 0.05 }))).toBe(0);
  });

  it("does not count a curl with the torso leaning forward (seated or concentration curl)", () => {
    expect(reps(play(new CurlAnalyzer(), together, { view: "side", lean: 30 }))).toBe(0);
  });

  it("does not count a bend that never reaches the top (≤ countMaxElbowAngle)", () => {
    const shallow: [number, ArmAngle, ArmAngle][] = [
      [0, 170, 170],
      [300, 170, 170],
      [1000, 125, 125],
      [1800, 170, 170],
    ];
    expect(reps(play(new CurlAnalyzer(), shallow))).toBe(0);
  });

  it("needs the arm seen straight before a rep: a bent-arm fidget never counts", () => {
    // like putting gloves on: the elbow moves between ~95° and ~140°, never locking out
    const fidget: [number, ArmAngle, ArmAngle][] = [
      [0, 140, 140],
      [600, 95, 95],
      [1300, 140, 140],
      [1900, 95, 95],
      [2600, 140, 140],
    ];
    expect(reps(play(new CurlAnalyzer(), fidget))).toBe(0);
  });

  it("counts a rep already under way when tracking starts only if the arm ends straight", () => {
    const startsAtTop: [number, ArmAngle, ArmAngle][] = [
      [0, 50, 50],
      [800, 170, 170],
      [1400, 170, 170],
    ];
    expect(reps(play(new CurlAnalyzer(), startsAtTop))).toBe(1);
    const neverStraight: [number, ArmAngle, ArmAngle][] = [
      [0, 50, 50],
      [800, 138, 138],
      [1400, 138, 138],
    ];
    expect(reps(play(new CurlAnalyzer(), neverStraight))).toBe(0);
  });

  it("jitter: noise around the thresholds never counts a rep (hysteresis)", () => {
    const a = new CurlAnalyzer();
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * 2;
    let count = 0;
    for (let t = 0; t < 10_000; t += 33) {
      // straight arm with ±12° noise, then hovering around the top threshold with ±12°
      const base = t < 5000 ? 160 : CURL_RULESET.topElbowAngle;
      const r = a.step(frame({ left: base + 12 * rnd(), right: base + 12 * rnd() }), t);
      if (r.repCompleted) count += 1;
    }
    expect(count).toBe(0);
  });

  it("a rep that loses its arm for longer than maxGapMs is abandoned, never guessed", () => {
    const a = new CurlAnalyzer();
    play(a, [
      [0, 170, 170],
      [300, 170, 170],
      [1000, 40, 40],
    ]);
    for (let t = 1000; t < 1000 + CURL_RULESET.maxGapMs + 200; t += 33) {
      const r = a.step(frame({ left: null, right: null }), t);
      expect(r.tracking).toMatchObject({ reliable: false, reason: "low_visibility" });
      expect(r.features).toBeNull();
    }
    const rs = play(
      a,
      [
        [0, 60, 60],
        [600, 170, 170],
        [900, 170, 170],
      ],
      {},
      1000 + CURL_RULESET.maxGapMs + 200,
    );
    expect(reps(rs)).toBe(0);
  });

  it("withholds when a required landmark is outside the image (out_of_frame)", () => {
    const f = frame({ left: 170, right: 170 });
    for (const side of ["left", "right"] as const)
      f[`${side}_wrist`] = { ...f[`${side}_wrist`]!, y: 1.05 };
    const r = new CurlAnalyzer().step(f, 0);
    expect(r.tracking).toMatchObject({ reliable: false, reason: "out_of_frame" });
  });

  it("reset() clears the count and the arms", () => {
    const a = new CurlAnalyzer();
    play(a, together);
    a.reset();
    expect(a.step(frame({ left: 170, right: 170 }), 0).reps).toBe(0);
  });
});

describe("curl feedback (FR-06)", () => {
  it("ruleset v1 declares no feedback rules and never emits a cue", () => {
    expect(CURL_RULES).toEqual([]);
    const all = [
      ...play(new CurlAnalyzer(), together),
      ...play(new CurlAnalyzer(), alternating, { view: "side" }),
      ...play(new CurlAnalyzer(), together, { view: "three_quarter" }),
    ];
    expect(all.flatMap((r) => r.cues)).toEqual([]);
  });

  it("is not live: no contract cue rule, no catalogue tracking (ADR-0015 amendment)", () => {
    // enabling curl tracking is an owner decision; until then nothing outside this package and
    // its gate knows the analyzer exists
    expect(RULES_BY_EXERCISE.dumbbell_biceps_curl).toBeUndefined();
    expect(Object.values(CUE_RULES).some((r) => r.exercise_id === "dumbbell_biceps_curl")).toBe(
      false,
    );
    const catalog = JSON.parse(
      readFileSync(
        join(__dirname, "../../../data/exercise-catalog/dumbbell_biceps_curl.json"),
        "utf8",
      ),
    );
    expect(isTracked(catalog)).toBe(false);
  });
});
