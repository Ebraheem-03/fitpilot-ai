import { Quaternion, Vector3 } from "three";
import { forwardKinematics, limbRotation, type Pose, solveTwoBone, toLocal } from "../pose";
import { restWorldPosition, SEGMENT_LENGTHS } from "../skeleton";
import type { MotionDefinition } from "./types";

const deg = (d: number) => (d * Math.PI) / 180;
const aboutX = (rad: number) => new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), rad);

/**
 * Push-up (side-on demo), authored as a function of depth s ∈ [0, 1] (0 high plank with the
 * arms nearly locked, 1 chest close to the floor, elbows about 90°).
 *
 * The body is one straight line pivoting about the ankles: the character is pitched face-down
 * by `90° − tilt` and `tilt` shrinks as it lowers. The ankles and the toes are fixed in the
 * world, so the feet cannot slide or sink by construction. Each hand is an IK target planted
 * flat on the floor, so the contacts are exact, and the elbows flare back and out from the
 * shoulder-hand line. The top tilt is derived from the arm length so the arms start nearly
 * straight with the hands directly under the shoulders.
 */
export const PUSH_UP_PARAMS = {
  /** ankle joint height with the toes on the floor (toe tip is 0.175 m below the ankle bone) */
  ankleHeight: 0.175,
  /** z of the ankles; puts the body's centre near the origin so the camera framing works */
  ankleZ: -0.85,
  /** wrist height with the hand flat: hand mesh is 0.045 m thick above the floor */
  wristHeight: 0.045,
  handHalfWidth: 0.23,
  /** shoulder-to-wrist distance at the top (full reach is 0.55 m, elbows soft at ≈ 167°) */
  topReach: 0.546,
  /** body angle above the floor at the bottom */
  bottomTilt: deg(9),
  neckExtend: deg(-10),
  headExtend: deg(-8),
} as const;

const SHOULDER = restWorldPosition("upper_arm_l");
/** distance from the ankle bone to the shoulder along the straight body */
const ANKLE_TO_SHOULDER = SHOULDER[1] - restWorldPosition("foot_l")[1];
const ANKLE_TO_HIPS = restWorldPosition("hips")[1] - restWorldPosition("foot_l")[1];
const SHOULDER_TO_HAND_X = PUSH_UP_PARAMS.handHalfWidth - SHOULDER[0];

const TOP_TILT = Math.asin(
  (PUSH_UP_PARAMS.wristHeight +
    Math.sqrt(PUSH_UP_PARAMS.topReach ** 2 - SHOULDER_TO_HAND_X ** 2) -
    PUSH_UP_PARAMS.ankleHeight) /
    ANKLE_TO_SHOULDER,
);

/** Pitches the standing character face-down; head ends up towards +Z. */
const bodyRotation = (tilt: number) => aboutX(Math.PI / 2 - tilt);
/** Toes pointing at the floor with the top of the foot facing forward (+Z). */
const FOOT_WORLD = aboutX(Math.PI / 2);
/** Fingers pointing forward (+Z), back of the hand up. */
const HAND_WORLD = aboutX(-Math.PI / 2);

function body(tilt: number) {
  const rotation = bodyRotation(tilt);
  const p = PUSH_UP_PARAMS;
  const hips = new Vector3(0, p.ankleHeight, p.ankleZ).add(
    new Vector3(0, ANKLE_TO_HIPS, 0).applyQuaternion(rotation),
  );
  const rotations: Pose["rotations"] = {
    hips: rotation,
    neck: aboutX(p.neckExtend),
    head: aboutX(p.headExtend),
  };
  return { rotations, hips, trunk: forwardKinematics({ rotations, hips }) };
}

/** Hands stay where they are at the top, directly under the shoulders. */
const HANDS_Z = body(TOP_TILT).trunk.position.upper_arm_l.z;

export function pushUpPose(s: number): Pose {
  const p = PUSH_UP_PARAMS;
  const { rotations, hips, trunk } = body(TOP_TILT + (p.bottomTilt - TOP_TILT) * s);
  for (const side of ["l", "r"] as const) {
    const x = side === "l" ? 1 : -1;
    // Legs: rigid and straight with the body; the feet hold their world orientation on the toes.
    rotations[`foot_${side}`] = toLocal(trunk.rotation.hips, FOOT_WORLD);

    // Arms: hand planted flat, elbow flexed back and out from the shoulder-hand line.
    const shoulder = trunk.position[`upper_arm_${side}`];
    const hand = new Vector3(p.handHalfWidth * x, p.wristHeight, HANDS_Z);
    const pole = new Vector3(0.8 * x, 0.3, -1);
    const { joint: elbow, end } = solveTwoBone(
      shoulder,
      hand,
      SEGMENT_LENGTHS.upperArm,
      SEGMENT_LENGTHS.forearm,
      pole,
    );
    const bend = elbow.clone().sub(shoulder.clone().add(end).multiplyScalar(0.5));
    const upperWorld = limbRotation(shoulder, elbow, bend);
    const forearmWorld = limbRotation(elbow, end, bend);
    rotations[`upper_arm_${side}`] = toLocal(trunk.rotation.chest, upperWorld);
    rotations[`forearm_${side}`] = toLocal(upperWorld, forearmWorld);
    rotations[`hand_${side}`] = toLocal(forearmWorld, HAND_WORLD);
  }
  return { rotations, hips };
}

/** Depth per phase; timings come from the catalogue's `animation.phases` (principle 2). */
export const PUSH_UP_MOTION: MotionDefinition = {
  pose: pushUpPose,
  phaseDepth: {
    top: [0, 0],
    lowering: [0, 1],
    bottom: [1, 1],
    pressing: [1, 0],
  },
};
