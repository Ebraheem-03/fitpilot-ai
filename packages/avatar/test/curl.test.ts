import { Vector3 } from "three";
import { describe, expect, it } from "vitest";
import { ANKLE_HEIGHT, CURL_MOTION, CURL_PARAMS, curlPose, forwardKinematics } from "../src";

/**
 * Joint-range review for the generated dumbbell biceps curl (risk §15). Ranges are plausibility
 * bounds for a demo, not coaching thresholds: they never feed `exercise-rules`.
 */
const depths = Array.from({ length: 21 }, (_, i) => i / 20);
const deg = (rad: number) => (rad * 180) / Math.PI;
const world = (d: number) => forwardKinematics(curlPose(d));
const angleAt = (a: Vector3, b: Vector3, c: Vector3) =>
  deg(a.clone().sub(b).angleTo(c.clone().sub(b)));
const sides = [
  ["l", 1],
  ["r", -1],
] as const;

describe("curl motion", () => {
  it("is defined for every phase of the catalogue timeline", () => {
    expect(Object.keys(CURL_MOTION.phaseDepth).sort()).toEqual(
      ["curling", "lowering", "start", "top"].sort(),
    );
  });

  it.each(depths)("keeps both ankles pinned and feet flat at depth %s", (d) => {
    const w = world(d);
    for (const [s, x] of sides) {
      const pinned = new Vector3(CURL_PARAMS.stanceHalfWidth * x, ANKLE_HEIGHT, 0);
      expect(w.position[`foot_${s}`].distanceTo(pinned)).toBeLessThan(1e-6);
      expect(new Vector3(0, 1, 0).applyQuaternion(w.rotation[`foot_${s}`]).y).toBeGreaterThan(
        0.9999,
      );
    }
  });

  it.each(depths)("holds the body still: no swing, trunk upright at depth %s", (d) => {
    const at = world(d).position;
    const start = world(0).position;
    for (const bone of ["hips", "chest", "neck", "head"] as const) {
      expect(at[bone].distanceTo(start[bone]), bone).toBeLessThan(1e-9);
    }
    expect(
      deg(
        at.neck
          .clone()
          .sub(at.hips)
          .angleTo(new Vector3(0, 1, 0)),
      ),
    ).toBeLessThan(3);
  });

  it("starts with the arms nearly straight and ends fully curled", () => {
    for (const [s] of sides) {
      const start = world(0).position;
      expect(
        angleAt(start[`upper_arm_${s}`], start[`forearm_${s}`], start[`hand_${s}`]),
      ).toBeGreaterThan(165);
      const top = world(1).position;
      const elbow = angleAt(top[`upper_arm_${s}`], top[`forearm_${s}`], top[`hand_${s}`]);
      expect(elbow).toBeGreaterThan(25);
      expect(elbow).toBeLessThan(55);
    }
  });

  it("flexes the elbow monotonically with depth", () => {
    let last = 181;
    for (const d of depths) {
      const p = world(d).position;
      const elbow = angleAt(p.upper_arm_l, p.forearm_l, p.hand_l);
      expect(elbow).toBeLessThanOrEqual(last + 1e-9);
      last = elbow;
    }
  });

  it.each(depths)("keeps the elbows at the sides at depth %s", (d) => {
    const w = world(d);
    for (const [s, x] of sides) {
      const shoulder = w.position[`upper_arm_${s}`];
      const elbow = w.position[`forearm_${s}`];
      // upper arm within 10° of vertical, and the elbow never drifts forward of the shoulder
      const upper = elbow.clone().sub(shoulder);
      expect(deg(upper.angleTo(new Vector3(0, -1, 0)))).toBeLessThan(10);
      expect(Math.abs(elbow.z - shoulder.z)).toBeLessThan(0.02);
      expect((elbow.x - shoulder.x) * x).toBeGreaterThanOrEqual(0); // never tucked across the body
    }
  });

  it.each(depths)("keeps the curled hand below the shoulder at depth %s", (d) => {
    const p = world(d).position;
    for (const [s] of sides) {
      expect(p[`hand_${s}`].y).toBeLessThan(p[`upper_arm_${s}`].y - 0.05);
      expect(p[`hand_${s}`].z).toBeGreaterThanOrEqual(-0.01); // wrist flexes forward, not back
    }
  });

  it.each(depths)("moves both arms together at depth %s", (d) => {
    const p = world(d).position;
    expect(p.hand_l.y).toBeCloseTo(p.hand_r.y, 9);
    expect(p.hand_l.z).toBeCloseTo(p.hand_r.z, 9);
  });
});
