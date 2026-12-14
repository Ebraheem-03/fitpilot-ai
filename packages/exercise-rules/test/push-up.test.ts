import { readFileSync } from "node:fs";
import { join } from "node:path";
import { cueRuleViolation } from "@fitpilot/exercise-contracts";
import { describe, expect, it } from "vitest";
import {
  type AnalysisResult,
  explainCue,
  type LandmarkFrame,
  PUSH_UP_RULES,
  PUSH_UP_RULESET,
  PushUpAnalyzer,
  type PushUpPhase,
  type PushUpRuleset,
  RULES_BY_EXERCISE,
} from "../src";

/**
 * Synthetic side-view push-up frames (left side towards the camera, head on the left, feet on
 * the right). Wrist and toes stay planted; the elbow angle sets the shoulder height, and the hip
 * sits on the shoulder–ankle line unless `sag` lowers it. Image-height units, y grows downwards.
 * These prove the state machine and the rules; the annotated recordings in
 * data/evaluation-fixtures/vision/push_up are the evidence that it works on people (FR-05).
 */
interface Pose {
  elbow: number;
  /** hip drop below the shoulder–ankle line, image units (+ = sag, − = pike) */
  sag?: number;
  visibility?: number;
  /** 1 = side-on (right side hidden behind, deep z), 0 = facing the camera */
  side?: number;
  /** knee bend: a knee push-up rests on the knees */
  kneesDown?: boolean;
  /** rotate the whole body about the toes (deg, + = head up): incline / standing */
  raise?: number;
  /** shift the hands along the floor (image units) */
  handShift?: number;
}

const ARM = 0.13; // upper arm = forearm
const FLOOR = 0.8;

function frame(p: Pose): LandmarkFrame {
  const v = p.visibility ?? 0.95;
  const wrist = { x: 0.3 + (p.handShift ?? 0), y: FLOOR };
  const rad = (p.elbow * Math.PI) / 180;
  // shoulder–wrist distance from the elbow angle (law of cosines), shoulder straight above
  const d = Math.sqrt(2 * ARM * ARM * (1 - Math.cos(rad)));
  const shoulder0 = { x: wrist.x, y: wrist.y - d };
  // elbow: apex of the isosceles triangle, pointing towards the feet
  const half = Math.sqrt(Math.max(0, ARM * ARM - (d / 2) ** 2));
  const elbow0 = { x: wrist.x + half, y: wrist.y - d / 2 };
  const ankle = { x: 0.9, y: FLOOR - 0.02 };
  // optional rotation of the upper body about the toes (incline, standing up)
  const rot = ((p.raise ?? 0) * Math.PI) / 180;
  const turn = (q: { x: number; y: number }) => {
    const dx = q.x - ankle.x;
    const dy = q.y - ankle.y;
    return {
      x: ankle.x + dx * Math.cos(rot) + dy * Math.sin(rot),
      y: ankle.y - dx * Math.sin(rot) + dy * Math.cos(rot),
    };
  };
  const shoulder = turn(shoulder0);
  const elbow = turn(elbow0);
  const wristT = turn(wrist);
  const hipOnLine = {
    x: shoulder.x + 0.42 * (ankle.x - shoulder.x),
    y: shoulder.y + 0.42 * (ankle.y - shoulder.y),
  };
  const hip = { x: hipOnLine.x, y: hipOnLine.y + (p.sag ?? 0) };
  const knee = p.kneesDown
    ? { x: hip.x + 0.18, y: FLOOR }
    : { x: (hip.x + ankle.x) / 2, y: (hip.y + ankle.y) / 2 };
  const ankleK = p.kneesDown ? { x: knee.x + 0.12, y: FLOOR - 0.12 } : ankle;
  const s = p.side ?? 1;
  const near = (q: { x: number; y: number }) => ({ ...q, z: 0, visibility: v });
  // far side: right behind the near side when side-on (same x and y, deeper z), spread across
  // the image when the person faces the camera (big Δx, same depth)
  const far = (q: { x: number; y: number }) => ({
    x: q.x + (1 - s) * 0.18,
    y: q.y,
    z: 0.25 * s,
    visibility: v,
  });
  return {
    left_shoulder: near(shoulder),
    left_elbow: near(elbow),
    left_wrist: near(wristT),
    left_hip: near(hip),
    left_knee: near(knee),
    left_ankle: near(ankleK),
    right_shoulder: far(shoulder),
    right_hip: far(hip),
  };
}

/** Feeds `reps` push-ups from the top down to `bottom` degrees and back, ~30 fps. */
function run(
  a: PushUpAnalyzer,
  reps: number,
  opts: Partial<Pose> & { bottom?: number; startMs?: number; hold?: number } = {},
) {
  const bottom = opts.bottom ?? 75;
  let t = opts.startMs ?? 0;
  const out: AnalysisResult<PushUpPhase>[] = [];
  const step = (elbow: number) => out.push(a.step(frame({ ...opts, elbow }), (t += 33)));
  for (let i = 0; i < 10; i++) step(170);
  for (let r = 0; r < reps; r++) {
    for (let e = 170; e >= bottom; e -= 3) step(e);
    for (let i = 0; i < (opts.hold ?? 3); i++) step(bottom);
    for (let e = bottom; e <= 170; e += 3) step(e);
    for (let i = 0; i < 8; i++) step(170);
  }
  return { out, t };
}

const counted = (out: { repCompleted: boolean }[]) => out.filter((r) => r.repCompleted).length;

describe("PushUpAnalyzer — counting", () => {
  it("counts full push-ups exactly once each", () => {
    const { out } = run(new PushUpAnalyzer(), 3);
    expect(counted(out)).toBe(3);
    expect(out.at(-1)!.reps).toBe(3);
  });

  it("goes through the catalogue's phases in order", () => {
    const { out } = run(new PushUpAnalyzer(), 1);
    const phases = out.map((r) => r.phase).filter((p, i, all) => p !== all[i - 1]);
    expect(phases).toEqual(["top", "lowering", "bottom", "pressing", "top"]);
  });

  it("counts a person facing the other way (right side towards the camera)", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    for (let r = 0; r < 2; r++) {
      const seq = [
        ...Array(10).fill(170),
        ...range(170, 75, -3),
        ...range(75, 170, 3),
        ...Array(8).fill(170),
      ];
      for (const e of seq) reps = a.step(mirror(frame({ elbow: e })), (t += 33)).reps;
    }
    expect(reps).toBe(2);
  });

  it("doesn't count a dip that never bends the elbows near push-up depth", () => {
    const { out } = run(new PushUpAnalyzer(), 3, { bottom: 140 });
    expect(counted(out)).toBe(0);
  });

  it("doesn't count a rep faster than the minimum rep time", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
    const seq = [...range(170, 70, -25), ...range(70, 170, 25)];
    let reps = 0;
    for (const e of seq) reps = a.step(frame({ elbow: e }), (t += 33)).reps;
    for (let i = 0; i < 5; i++) reps = a.step(frame({ elbow: 170 }), (t += 33)).reps;
    expect(reps).toBe(0);
  });

  it("jitter: elbow noise around the top or the bottom threshold never counts a rep", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    const { topElbowAngle, bottomElbowAngle } = PUSH_UP_RULESET;
    for (let i = 0; i < 200; i++) {
      a.step(frame({ elbow: topElbowAngle + (i % 2 ? 4 : -4) }), (t += 33));
    }
    for (let i = 0; i < 200; i++) {
      a.step(frame({ elbow: bottomElbowAngle + (i % 2 ? 4 : -4) }), (t += 33));
    }
    expect(a.step(frame({ elbow: bottomElbowAngle }), (t += 33)).reps).toBe(0);
  });

  it("jitter: a noisy but real rep still counts once (hysteresis, no double count)", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    let completions = 0;
    const seq = [
      ...Array(10).fill(170),
      ...range(170, 70, -3),
      ...range(70, 170, 3),
      ...Array(10).fill(170),
    ];
    for (const [i, e] of seq.entries()) {
      const r = a.step(frame({ elbow: e + (i % 2 ? 5 : -5) }), (t += 33));
      reps = r.reps;
      if (r.repCompleted) completions += 1;
    }
    expect(reps).toBe(1);
    expect(completions).toBe(1);
  });

  it("counts a rep when tracking starts at the bottom and the press back up is seen", () => {
    // a set filmed from the bottom position: the bottom and the return to the top are visible,
    // which is what the fixture labels count as a rep
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    for (let i = 0; i < 5; i++) reps = a.step(frame({ elbow: 75 }), (t += 33)).reps;
    for (const e of range(75, 170, 3)) reps = a.step(frame({ elbow: e }), (t += 33)).reps;
    expect(reps).toBe(1);
  });

  it("counts a rep when tracking starts mid-descent", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    const seq = [...range(125, 75, -3), ...range(75, 170, 3), ...Array(8).fill(170)];
    for (const e of seq) reps = a.step(frame({ elbow: e }), (t += 33)).reps;
    expect(reps).toBe(1);
  });

  it("jitter: one frame out of the plank posture doesn't end the rep; a sustained one does", () => {
    const blip = new PushUpAnalyzer();
    const stood = new PushUpAnalyzer();
    for (const [a, frames] of [
      [blip, 1],
      [stood, 30],
    ] as const) {
      let t = 0;
      for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
      for (const e of range(170, 75, -3)) a.step(frame({ elbow: e }), (t += 33));
      for (let i = 0; i < frames; i++) a.step(frame({ elbow: 75, kneesDown: true }), (t += 33));
      for (const e of range(75, 170, 3)) a.step(frame({ elbow: e }), (t += 33));
      for (let i = 0; i < 8; i++) a.step(frame({ elbow: 170 }), (t += 33));
    }
    expect(blip.step(frame({ elbow: 170 }), 100_000).reps).toBe(1);
    expect(stood.step(frame({ elbow: 170 }), 100_000).reps).toBe(0);
  });

  it("only starts at the bottom on the first tracked frame, never after a lost rep", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
    for (const e of range(170, 75, -3)) a.step(frame({ elbow: e }), (t += 33));
    t += 2000; // tracking lost for longer than the gap limit at the bottom
    let reps = 0;
    for (const e of range(75, 170, 3)) reps = a.step(frame({ elbow: e }), (t += 33)).reps;
    expect(reps).toBe(0);
  });

  it("abandons a rep when the view turns unsupported mid-rep", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
    for (const e of range(170, 75, -3)) a.step(frame({ elbow: e }), (t += 33));
    // the person turns to face the camera for a while (not a one-frame glitch)
    for (let i = 0; i < 20; i++) a.step(frame({ elbow: 75, side: 0 }), (t += 33));
    let reps = 0;
    for (const e of range(75, 170, 3)) reps = a.step(frame({ elbow: e }), (t += 33)).reps;
    expect(reps).toBe(0);
  });

  it("counts reps whose upper arm looks short in 2D (elbows flared towards the camera)", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    const flare = (e: number): LandmarkFrame => {
      const f = frame({ elbow: e });
      // pull the elbow towards the shoulder in the image: the upper arm points at the camera
      const s = f.left_shoulder!;
      const el = f.left_elbow!;
      return {
        ...f,
        left_elbow: { ...el, x: s.x + (el.x - s.x) * 0.6, y: s.y + (el.y - s.y) * 0.6 },
      };
    };
    for (let i = 0; i < 10; i++) a.step(flare(170), (t += 33));
    for (const e of [...range(170, 70, -3), ...range(70, 170, 3)])
      reps = a.step(flare(e), (t += 33)).reps;
    for (let i = 0; i < 8; i++) reps = a.step(flare(170), (t += 33)).reps;
    expect(reps).toBe(1);
  });

  it("keeps a rep through a short dropout and abandons it after a long one", () => {
    const short = new PushUpAnalyzer();
    const long = new PushUpAnalyzer();
    for (const [a, gapFrames] of [
      [short, 10],
      [long, 60],
    ] as const) {
      let t = 0;
      for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
      for (const e of range(170, 75, -3)) a.step(frame({ elbow: e }), (t += 33));
      for (let i = 0; i < gapFrames; i++) a.step({}, (t += 33));
      for (const e of range(75, 170, 3)) a.step(frame({ elbow: e }), (t += 33));
      for (let i = 0; i < 8; i++) a.step(frame({ elbow: 170 }), (t += 33));
    }
    expect(short.step(frame({ elbow: 170 }), 100_000).reps).toBe(1);
    expect(long.step(frame({ elbow: 170 }), 100_000).reps).toBe(0);
  });
});

describe("PushUpAnalyzer — body-line check for counting", () => {
  it("doesn't count arm bends while not in a plank (standing or upright, e.g. a wall push)", () => {
    const { out } = run(new PushUpAnalyzer(), 3, { raise: 60 });
    expect(counted(out)).toBe(0);
  });

  it("doesn't count knee push-ups (legs not straight)", () => {
    const { out } = run(new PushUpAnalyzer(), 3, { kneesDown: true });
    expect(counted(out)).toBe(0);
  });

  it("doesn't count when the hips are folded far out of line (a pike or a crouch)", () => {
    const { out } = run(new PushUpAnalyzer(), 3, { sag: -0.2 });
    expect(counted(out)).toBe(0);
  });

  it("doesn't count when the hands travel during the rep (walking, not pushing)", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    for (let i = 0; i < 10; i++) a.step(frame({ elbow: 170 }), (t += 33));
    const seq = [...range(170, 75, -3), ...range(75, 170, 3)];
    let reps = 0;
    seq.forEach((e, i) => {
      reps = a.step(frame({ elbow: e, handShift: (-0.4 * i) / seq.length }), (t += 33)).reps;
    });
    for (let i = 0; i < 8; i++) {
      reps = a.step(frame({ elbow: 170, handShift: -0.4 }), (t += 33)).reps;
    }
    expect(reps).toBe(0);
  });
});

describe("PushUpAnalyzer — refusal (FR-04: never pretend)", () => {
  it("withholds analysis and cues when landmarks are not visible", () => {
    const r = new PushUpAnalyzer().step(frame({ elbow: 90, visibility: 0.2 }), 0);
    expect(r.tracking.reliable).toBe(false);
    expect(r.tracking.reason).toBe("low_visibility");
    expect(r.features).toBeNull();
    expect(r.cues).toEqual([]);
  });

  it("flags a view facing the camera as unsupported and counts nothing", () => {
    const { out } = run(new PushUpAnalyzer(), 3, { side: 0 });
    expect(counted(out)).toBe(0);
    expect(out.every((r) => !r.tracking.reliable)).toBe(true);
    expect(out.some((r) => r.tracking.reason === "unsupported_view")).toBe(true);
  });

  it("jitter: a single frame that looks front-on doesn't flip a side view to unsupported", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    const seq = [
      ...Array(10).fill(170),
      ...range(170, 75, -3),
      ...range(75, 170, 3),
      ...Array(8).fill(170),
    ];
    seq.forEach((e, i) => {
      // every 15th frame the far shoulder jumps sideways (a landmark glitch)
      reps = a.step(frame({ elbow: e, side: i % 15 === 7 ? 0 : 1 }), (t += 33)).reps;
    });
    expect(reps).toBe(1);
  });

  it("fails open on the view when there is no view evidence (far shoulder hidden, no depth)", () => {
    // Pinned on purpose: a true side view hides the far shoulder, and a model without z gives no
    // yaw, so "no evidence" can't mean "unsupported" or no side view would ever be analysed.
    // The cost: a front view with a hidden far shoulder and no depth is not refused by this
    // check (the arm-segment and plank checks still apply).
    const noEvidence = (e: number): LandmarkFrame => {
      const f = frame({ elbow: e });
      const strip = <T extends object>(lm: T) => {
        const { z: _z, ...rest } = lm as T & { z?: number };
        return rest as T;
      };
      const out: LandmarkFrame = {};
      for (const [name, lm] of Object.entries(f)) {
        (out as Record<string, unknown>)[name] = name.startsWith("right_")
          ? { ...strip(lm!), visibility: 0.2 }
          : strip(lm!);
      }
      return out;
    };
    const a = new PushUpAnalyzer();
    let t = 0;
    let reps = 0;
    const results = [];
    for (const e of [
      ...Array(10).fill(170),
      ...range(170, 75, -3),
      ...range(75, 170, 3),
      ...Array(8).fill(170),
    ]) {
      const r = a.step(noEvidence(e), (t += 33));
      results.push(r);
      reps = r.reps;
    }
    expect(results.some((r) => r.tracking.reason === "unsupported_view")).toBe(false);
    expect(reps).toBe(1);
  });

  it("keeps refusing when view evidence disappears after a front view (no silent fail-open)", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    for (let i = 0; i < 20; i++) a.step(frame({ elbow: 170, side: 0 }), (t += 33));
    // the far shoulder drops below the visibility bar and depth vanishes: no new evidence
    const blind = frame({ elbow: 170, side: 0 });
    blind.right_shoulder = { ...blind.right_shoulder!, visibility: 0.2 };
    for (const k of Object.keys(blind) as (keyof LandmarkFrame)[]) {
      const { z: _z, ...rest } = blind[k]!;
      blind[k] = rest;
    }
    expect(a.step(blind, (t += 33)).tracking.reason).toBe("unsupported_view");
  });

  it("withholds with out_of_frame when a required landmark is outside the image", () => {
    const f = frame({ elbow: 160 });
    f.left_ankle = { ...f.left_ankle!, y: 1.05 };
    const r = new PushUpAnalyzer().step(f, 0);
    expect(r.tracking).toMatchObject({ reliable: false, reason: "out_of_frame" });
  });

  it("emits nothing while tracking is unreliable", () => {
    const a = new PushUpAnalyzer();
    const { out } = run(a, 2, { bottom: 75, visibility: 0.3 });
    expect(out.flatMap((r) => r.cues)).toEqual([]);
    expect(counted(out)).toBe(0);
  });
});

describe("PushUpAnalyzer — cue rules (declared, uncalibrated)", () => {
  it("emits no cue on a full-depth rep with a straight body line", () => {
    const { out } = run(new PushUpAnalyzer(), 2);
    expect(counted(out)).toBe(2);
    expect(out.flatMap((r) => r.cues)).toEqual([]);
  });

  it("doesn't call a short, noisy full-depth bottom shallow (needs several frames of evidence)", () => {
    // a fast push-up: the elbow reaches 82–90° for only two frames. The smoothed angle lags and
    // never gets below 100°, so one smoothed minimum alone would read it as shallow.
    const a = new PushUpAnalyzer();
    let t = 0;
    const out: AnalysisResult<PushUpPhase>[] = [];
    const step = (e: number) => out.push(a.step(frame({ elbow: e }), (t += 33)));
    for (let i = 0; i < 10; i++) step(170);
    for (const e of [150, 130, 110, 82, 90]) step(e);
    for (const e of range(110, 170, 2)) step(e); // slower press: the rep lasts > minRepMs
    for (let i = 0; i < 8; i++) step(170);
    const done = out.find((r) => r.repCompleted);
    expect(done, "the rep still counts").toBeDefined();
    expect(Math.min(...out.map((r) => r.features?.elbow_angle_deg ?? 180))).toBeGreaterThan(
      PUSH_UP_RULESET.shallowElbowAngle,
    );
    expect(out.flatMap((r) => r.cues)).toEqual([]);
  });

  it("doesn't fire the depth cue when single noisy frames read straighter at a full-depth bottom", () => {
    const a = new PushUpAnalyzer();
    let t = 0;
    const out: AnalysisResult<PushUpPhase>[] = [];
    const step = (e: number) => out.push(a.step(frame({ elbow: e }), (t += 33)));
    for (let i = 0; i < 10; i++) step(170);
    for (const e of range(170, 85, -3)) step(e);
    // the bottom held for ~0.5 s, every third frame a landmark glitch reads 30° straighter
    for (let i = 0; i < 15; i++) step(i % 3 === 1 ? 115 : 85 + (i % 2 ? 3 : -3));
    for (const e of range(85, 170, 3)) step(e);
    for (let i = 0; i < 8; i++) step(170);
    expect(out.filter((r) => r.repCompleted)).toHaveLength(1);
    expect(out.flatMap((r) => r.cues)).toEqual([]);
  });

  it("reports the depth it judged: steadied over several frames, never below the threshold", () => {
    const bottom = PUSH_UP_RULESET.shallowElbowAngle + 6;
    const { out } = run(new PushUpAnalyzer(), 1, { bottom, hold: 6 });
    const cue = out.flatMap((r) => r.cues).find((c) => c.rule_id === "push_up.depth.shallow")!;
    expect(cue).toBeDefined();
    expect(cue.measurements.min_elbow_angle_deg).toBeGreaterThan(PUSH_UP_RULESET.shallowElbowAngle);
    expect(cue.measurements.min_elbow_angle_deg).toBeLessThanOrEqual(bottom + 1);
  });

  it("emits a traceable shallow-depth cue on a counted rep that stays shallow", () => {
    const bottom = PUSH_UP_RULESET.shallowElbowAngle + 6;
    expect(bottom).toBeLessThanOrEqual(PUSH_UP_RULESET.countMaxElbowAngle);
    const { out } = run(new PushUpAnalyzer(), 1, { bottom });
    const done = out.find((r) => r.repCompleted)!;
    expect(done).toBeDefined();
    expect(done.cues.map((c) => c.rule_id)).toEqual(["push_up.depth.shallow"]);
    expect(done.cues[0]!.measurements.min_elbow_angle_deg).toBeGreaterThan(
      PUSH_UP_RULESET.shallowElbowAngle,
    );
  });

  it("emits a hip-sag cue when the hips drop below the body line during a counted rep", () => {
    const { out } = run(new PushUpAnalyzer(), 1, { sag: 0.07 });
    const done = out.find((r) => r.repCompleted)!;
    expect(done).toBeDefined();
    const cue = done.cues.find((c) => c.rule_id === "push_up.hips.sag")!;
    expect(cue).toBeDefined();
    expect(cue.measurements.hip_sag_deg).toBeGreaterThan(PUSH_UP_RULESET.maxHipSagDeg);
  });

  it("doesn't call raised hips (a slight pike) a sag", () => {
    const { out } = run(new PushUpAnalyzer(), 1, { sag: -0.05 });
    expect(out.flatMap((r) => r.cues).filter((c) => c.rule_id === "push_up.hips.sag")).toEqual([]);
  });

  it("only emits cues the session-event contract accepts, explained, at the catalogue's version", () => {
    const catalog = JSON.parse(
      readFileSync(join(__dirname, "../../../data/exercise-catalog/push_up.json"), "utf8"),
    );
    expect(catalog.ruleset_version).toBe(PUSH_UP_RULESET.version);
    const cues = [
      ...run(new PushUpAnalyzer(), 1, { bottom: PUSH_UP_RULESET.shallowElbowAngle + 6 }).out,
      ...run(new PushUpAnalyzer(), 1, { sag: 0.07 }).out,
    ].flatMap((r) => r.cues);
    expect(new Set(cues.map((c) => c.rule_id))).toEqual(
      new Set(PUSH_UP_RULES.map((r) => r.rule_id)),
    );
    for (const cue of cues) {
      expect(
        cueRuleViolation(
          cue.rule_id,
          "push_up",
          Object.keys(cue.measurements),
          cue.ruleset_version,
        ),
      ).toBeNull();
      const rule = PUSH_UP_RULES.find((r) => r.rule_id === cue.rule_id)!;
      expect(cue.message).toBe(rule.message);
      expect(cue.priority).toBe(rule.priority);
      expect(explainCue(cue.message_id)?.explanation).toBe(rule.explanation);
    }
  });

  it("is registered for push_up with unique rule and message ids", () => {
    expect(RULES_BY_EXERCISE.push_up).toBe(PUSH_UP_RULES);
    const ids = PUSH_UP_RULES.map((r) => r.rule_id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(new Set(PUSH_UP_RULES.map((r) => r.message_id)).size).toBe(ids.length);
    for (const r of PUSH_UP_RULES) expect(r.rule_id.startsWith("push_up.")).toBe(true);
  });

  it("can switch a rule off with an infinite threshold (how a version keeps old behaviour)", () => {
    const off: PushUpRuleset = { ...PUSH_UP_RULESET, maxHipSagDeg: Infinity };
    const { out } = run(new PushUpAnalyzer(off), 1, { sag: 0.07 });
    expect(counted(out)).toBe(1);
    expect(out.flatMap((r) => r.cues)).toEqual([]);
  });

  it("reports elbow angle and hip sag as features while tracking", () => {
    const r = run(new PushUpAnalyzer(), 1).out.at(-1)!;
    expect(r.features).toMatchObject({ elbow_angle_deg: expect.any(Number) });
    expect(r.features).toHaveProperty("hip_sag_deg");
  });
});

function range(from: number, to: number, step: number): number[] {
  const out: number[] = [];
  for (let v = from; step > 0 ? v <= to : v >= to; v += step) out.push(v);
  return out;
}

/** Swap left and right and flip x: the same push-up seen from the other side. */
function mirror(f: LandmarkFrame): LandmarkFrame {
  const out: LandmarkFrame = {};
  for (const [name, lm] of Object.entries(f)) {
    const swapped = name.startsWith("left_")
      ? name.replace("left_", "right_")
      : name.replace("right_", "left_");
    (out as Record<string, unknown>)[swapped] = { ...lm, x: 1.2 - lm!.x };
  }
  return out;
}
