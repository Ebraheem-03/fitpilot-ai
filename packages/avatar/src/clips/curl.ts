import { Quaternion, Vector3 } from "three";
import { forwardKinematics, limbRotation, type Pose, solveTwoBone, toLocal } from "../pose";
import { ANKLE_HEIGHT, SEGMENT_LENGTHS } from "../skeleton";
import type { MotionDefinition } from "./types";

const deg = (d: number) => (d * Math.PI) / 180;
const aboutX = (rad: number) => new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), rad);
const aboutY = (rad: number) => new Quaternion().setFromAxisAngle(new Vector3(0, 1, 0), rad);
const aboutZ = (rad: number) => new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), rad);

/**
 * Standing dumbbell biceps curl, authored as a function of curl depth s ∈ [0, 1] (0 arms
 * hanging with a soft elbow, 1 fully curled). Only the forearms move: the trunk, hips and upper
 * arms stay put ("no swinging, elbows at your sides"), and the feet are IK targets fixed on the
 * floor so they cannot slide or clip by construction. The mannequin has no hand geometry for
 * a dumbbell, so the weights are not drawn.
 */
export const CURL_PARAMS = {
  stanceHalfWidth: 0.12,
  toeOut: deg(10),
  standingHipHeight: 0.945,
  /** upper arms hang this far out from vertical so the elbows clear the hips */
  armAbduction: deg(5),
  /** elbow flexion (0 = straight) at the start and at the top of the curl */
  startElbowFlexion: deg(8),
  topElbowFlexion: deg(142),
} as const;

export function curlPose(s: number): Pose {
  const p = CURL_PARAMS;
  const hips = new Vector3(0, p.standingHipHeight, 0);
  const rotations: Pose["rotations"] = {};
  const trunk = forwardKinematics({ rotations, hips });

  for (const side of ["l", "r"] as const) {
    const x = side === "l" ? 1 : -1;
    // Legs: straight-ish, ankle pinned on the floor, knee over the toes.
    const yaw = aboutY(p.toeOut * x);
    const toes = new Vector3(0, 0, 1).applyQuaternion(yaw);
    const hip = trunk.position[`thigh_${side}`];
    const ankle = new Vector3(p.stanceHalfWidth * x, ANKLE_HEIGHT, 0);
    const { joint: knee, end } = solveTwoBone(
      hip,
      ankle,
      SEGMENT_LENGTHS.thigh,
      SEGMENT_LENGTHS.shin,
      toes,
    );
    const thighWorld = limbRotation(hip, knee, toes);
    const shinWorld = limbRotation(knee, end, toes);
    rotations[`thigh_${side}`] = toLocal(trunk.rotation.hips, thighWorld);
    rotations[`shin_${side}`] = toLocal(thighWorld, shinWorld);
    rotations[`foot_${side}`] = toLocal(shinWorld, yaw);

    // Arms: upper arm fixed beside the trunk; the elbow hinge (local X) does all the work.
    rotations[`upper_arm_${side}`] = aboutZ(p.armAbduction * x);
    const flexion = p.startElbowFlexion + (p.topElbowFlexion - p.startElbowFlexion) * s;
    rotations[`forearm_${side}`] = aboutX(-flexion);
  }
  return { rotations, hips };
}

/** Depth per phase; timings come from the catalogue's `animation.phases` (principle 2). */
export const CURL_MOTION: MotionDefinition = {
  pose: curlPose,
  phaseDepth: {
    start: [0, 0],
    curling: [0, 1],
    top: [1, 1],
    lowering: [1, 0],
  },
};
