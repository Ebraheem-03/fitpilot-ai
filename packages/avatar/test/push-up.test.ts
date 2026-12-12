import { Vector3 } from "three";
import { describe, expect, it } from "vitest";
import {
  forwardKinematics,
  PUSH_UP_MOTION,
  PUSH_UP_PARAMS,
  pushUpPose,
  SEGMENT_LENGTHS,
} from "../src";

/**
 * Joint-range review for the generated push-up (risk §15: "validate joint motion and floor
 * contact"). Ranges are plausibility bounds for a demo, not coaching thresholds: they never
 * feed `exercise-rules`.
 */
const depths = Array.from({ length: 21 }, (_, i) => i / 20);
const deg = (rad: number) => (rad * 180) / Math.PI;
const world = (d: number) => forwardKinematics(pushUpPose(d));
const angleAt = (a: Vector3, b: Vector3, c: Vector3) =>
  deg(a.clone().sub(b).angleTo(c.clone().sub(b)));
const sides = [
  ["l", 1],
  ["r", -1],
] as const;
const mid = (a: Vector3, b: Vector3) => a.clone().add(b).multiplyScalar(0.5);
const horizontal = (v: Vector3) => deg(Math.asin(v.clone().normalize().y));

describe("push-up motion", () => {
  it("is defined for every phase of the catalogue timeline", () => {
    expect(Object.keys(PUSH_UP_MOTION.phaseDepth).sort()).toEqual(
      ["bottom", "lowering", "pressing", "top"].sort(),
    );
  });

  it.each(depths)("keeps the feet planted on their toes at depth %s", (d) => {
    const w = world(d);
    const start = world(0);
    for (const [s] of sides) {
      const foot = `foot_${s}` as const;
      expect(w.position[foot].distanceTo(start.position[foot])).toBeLessThan(1e-9);
      expect(w.rotation[foot].angleTo(start.rotation[foot])).toBeLessThan(1e-6);
      // toes point at the floor, the sole faces the feet's side of the room (-Z)
      const toes = new Vector3(0, 0, 1).applyQuaternion(w.rotation[foot]);
      expect(toes.y).toBeLessThan(-0.9999);
      expect(w.position[foot].y).toBeCloseTo(PUSH_UP_PARAMS.ankleHeight, 9);
    }
  });

  it.each(depths)("keeps both palms planted flat under the hands at depth %s", (d) => {
    const w = world(d);
    const start = world(0);
    for (const [s, x] of sides) {
      const hand = `hand_${s}` as const;
      expect(w.position[hand].distanceTo(start.position[hand])).toBeLessThan(1e-6);
      expect(w.position[hand].y).toBeCloseTo(PUSH_UP_PARAMS.wristHeight, 6);
      expect(w.position[hand].x).toBeCloseTo(PUSH_UP_PARAMS.handHalfWidth * x, 6);
      // fingers point forward, the back of the hand faces up
      const fingers = new Vector3(0, -1, 0).applyQuaternion(w.rotation[hand]);
      expect(fingers.z).toBeGreaterThan(0.9999);
      expect(new Vector3(0, 0, 1).applyQuaternion(w.rotation[hand]).y).toBeGreaterThan(0.9999);
    }
  });

  it.each(depths)("never stretches an arm: segment lengths hold at depth %s", (d) => {
    const p = world(d).position;
    for (const [s] of sides) {
      expect(p[`upper_arm_${s}`].distanceTo(p[`forearm_${s}`])).toBeCloseTo(
        SEGMENT_LENGTHS.upperArm,
        6,
      );
      expect(p[`forearm_${s}`].distanceTo(p[`hand_${s}`])).toBeCloseTo(SEGMENT_LENGTHS.forearm, 6);
    }
  });

  it.each(depths)("holds a straight body line from head to heels at depth %s", (d) => {
    const p = world(d).position;
    const ankles = mid(p.foot_l, p.foot_r);
    expect(angleAt(p.neck, p.hips, ankles)).toBeGreaterThan(172);
    expect(angleAt(p.thigh_l, p.shin_l, p.foot_l)).toBeGreaterThan(178); // knees straight
    // hips neither sag nor pike: they sit on the shoulder-ankle line, within 3 cm
    const line = p.neck.clone().sub(ankles);
    const along = p.hips.clone().sub(ankles).dot(line.clone().normalize());
    const onLine = ankles.clone().add(line.normalize().multiplyScalar(along));
    expect(p.hips.distanceTo(onLine)).toBeLessThan(0.03);
  });

  it.each(depths)("keeps the body close to horizontal at depth %s", (d) => {
    const p = world(d).position;
    const body = horizontal(p.neck.clone().sub(mid(p.foot_l, p.foot_r)));
    expect(body).toBeGreaterThan(5);
    expect(body).toBeLessThan(25);
  });

  it("starts in a high plank: arms nearly locked, hands under the shoulders", () => {
    const p = world(0).position;
    for (const [s] of sides) {
      const elbow = angleAt(p[`upper_arm_${s}`], p[`forearm_${s}`], p[`hand_${s}`]);
      expect(elbow).toBeGreaterThan(160);
      expect(elbow).toBeLessThan(178);
      expect(Math.abs(p[`hand_${s}`].z - p[`upper_arm_${s}`].z)).toBeLessThan(0.03);
    }
  });

  it("reaches roughly a right angle at the elbows with the chest near the floor", () => {
    const p = world(1).position;
    for (const [s] of sides) {
      const elbow = angleAt(p[`upper_arm_${s}`], p[`forearm_${s}`], p[`hand_${s}`]);
      expect(elbow).toBeGreaterThan(60);
      expect(elbow).toBeLessThan(100);
    }
    expect(p.upper_arm_l.y).toBeLessThan(0.4); // shoulders low, close to the elbow height
  });

  it("lowers the shoulders and bends the elbows monotonically with depth", () => {
    let shoulder = Infinity;
    let elbow = 181;
    for (const d of depths) {
      const p = world(d).position;
      expect(p.upper_arm_l.y).toBeLessThanOrEqual(shoulder + 1e-9);
      const e = angleAt(p.upper_arm_l, p.forearm_l, p.hand_l);
      expect(e).toBeLessThanOrEqual(elbow + 1e-9);
      shoulder = p.upper_arm_l.y;
      elbow = e;
    }
  });

  it.each(depths)("flares the elbows out and back, never across the body, at depth %s", (d) => {
    const p = world(d).position;
    for (const [s, x] of sides) {
      const shoulder = p[`upper_arm_${s}`];
      const elbow = p[`forearm_${s}`];
      expect((elbow.x - shoulder.x) * x).toBeGreaterThanOrEqual(-1e-9);
      expect(elbow.z).toBeLessThanOrEqual(shoulder.z + 1e-9); // behind the shoulder, toward the feet
      // upper arm within ~60° of the body line in plan view (about 45° is the cue)
      const flare = deg(Math.atan2(Math.abs(elbow.x - shoulder.x), Math.abs(elbow.z - shoulder.z)));
      if (Math.abs(elbow.z - shoulder.z) > 0.05) expect(flare).toBeLessThan(60);
    }
  });
});
