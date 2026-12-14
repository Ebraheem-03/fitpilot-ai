import type { CameraView } from "@fitpilot/exercise-contracts";

/**
 * Camera placement per exercise (FR-04: "guide the member into an appropriate camera position").
 * The *view* comes from the catalogue (`camera_views`); the wording about how to stand or lie,
 * what the tracker needs to see, and which way the body is laid out is per exercise, because a
 * plank is not a squat. It describes the camera view, never the person (principle 1).
 *
 * Push-up first rep (M4 S4, the note on `PUSH_UP_RULESET`): the analyzer counts a rep whose
 * bottom and return were seen, even if the set began already low. We chose to SAY SO instead of
 * delaying the count until the member is "in position": a rep the member really did and the
 * labels define as a rep is not discarded, nothing is guessed, and a hold-back would need the
 * engine to start in a pre-set state and to guess when someone is "ready" (a guess the
 * member can't see). The set-up copy asks to start from the top of the plank and states the
 * consequence plainly.
 */
export interface Placement {
  /** which way the body is laid out in the picture, for the "too small / move closer" check */
  orientation: "upright" | "horizontal";
  /** the "Before you start" bullets about camera and body position */
  setup: readonly string[];
  /** shown when nobody is in view */
  noPerson: string;
  /** names what the tracker can't see, in the tracking-issue "low visibility" title */
  visibleParts: string;
  /** the detail under that title */
  lowVisibility: string;
  /** shown when the body isn't seen from a supported view */
  unsupportedView: string;
  /** shown when part of the body leaves the picture */
  outOfFrame: string;
}

const squat = (view: string): Placement => ({
  orientation: "upright",
  setup: [`Stand ${view} to the camera, 2–3 m away, with your whole body in the picture.`],
  noPerson: `Stand ${view} to the camera, about 2–3 m away, with your whole body in the picture.`,
  visibleParts: "hip, knee and ankle",
  lowVisibility: "Turn so your side faces the camera and nothing blocks your legs.",
  unsupportedView: "Squats are tracked from the side. Turn 90° so your side faces the camera.",
  outOfFrame: "Move back, or tilt the camera, until your head and feet are both visible.",
});

const GENERIC: Placement = {
  orientation: "upright",
  setup: ["Put the camera where your whole body is in the picture, 2–3 m away."],
  noPerson: "Step back until your whole body is in the picture.",
  visibleParts: "body",
  lowVisibility: "Make sure nothing blocks the camera's view of you.",
  unsupportedView: "Turn so the camera sees you the way the demonstration shows.",
  outOfFrame: "Move back, or tilt the camera, until your whole body is visible.",
};

const pushUp = (view: string): Placement => ({
  orientation: "horizontal",
  setup: [
    `Put the camera at floor level, 2–3 m away and ${view} to you, so your whole body from head to feet is in the picture, with room at both ends.`,
    "Start from the top of the push-up, in a straight-arm plank, as soon as the camera is on. If you begin already lowered, the first rep may be counted from the bottom.",
  ],
  noPerson: `Get into a plank on the floor with the camera at floor level and ${view}, about 2–3 m away, so your whole body is in the picture.`,
  visibleParts: "shoulder, elbow and wrist",
  lowVisibility:
    "Turn so your side faces the camera and nothing blocks your arms or legs. A low camera works best.",
  unsupportedView:
    "Push-ups are tracked from the side. Place the camera at floor level beside you, so your side faces it.",
  outOfFrame: "Move the camera back until your head, hands and feet are all in the picture.",
});

const BY_EXERCISE: Readonly<Record<string, (view: string) => Placement>> = {
  bodyweight_squat: squat,
  push_up: pushUp,
  // TODO(M5, FR-05): dumbbell_biceps_curl — standing, side and front views from the catalogue.
  // curl tracking is deferred to M5 by owner decision (2026-12-14, see ADR-0015 status); in M4 the curl stays a 3D demo with manual sets.
};

const VIEW_WORDS: Record<CameraView, string> = {
  side: "side-on",
  front: "from the front",
  front_45: "from the front at an angle",
};

/** "side-on", "side-on or from the front": what the catalogue says the camera may see. */
export const viewPhrase = (views: readonly CameraView[]): string =>
  views.map((v) => VIEW_WORDS[v]).join(" or ");

/**
 * The placement for an exercise. `camera_views` (the catalogue's) decide the view wording for
 * exercises that support more than a side view; the squat and push-up are side-only.
 */
export function placementFor(exercise: {
  id: string;
  camera_views?: readonly CameraView[];
}): Placement {
  const build = Object.hasOwn(BY_EXERCISE, exercise.id) ? BY_EXERCISE[exercise.id] : undefined;
  if (!build) return GENERIC;
  const views = exercise.camera_views?.length ? exercise.camera_views : (["side"] as const);
  return build(viewPhrase(views));
}
