import { MEDIAPIPE_POSE_INDEX } from "@fitpilot/exercise-contracts";
import { describe, expect, it } from "vitest";
import type { TrackingSnapshot } from "./engine/tracking";
import { guidance } from "./labels";
import { placementFor } from "./positioning";
import { LANDMARK_STRIDE, POSE_LANDMARK_COUNT } from "./worker/protocol";

const tracking = (patch: Partial<TrackingSnapshot> = {}): TrackingSnapshot => ({
  status: "tracking",
  issue: null,
  confidence: 0.9,
  fps: 30,
  slow: false,
  ...patch,
});
const PUSH_UP_LANDMARKS = [
  "left_shoulder",
  "left_elbow",
  "left_wrist",
  "left_hip",
  "left_knee",
  "left_ankle",
] as const;

/** shoulder at x = head, ankle at x = feet, all at the same height (a plank seen side-on) */
function plank(headX: number, feetX: number) {
  const a = new Float32Array(POSE_LANDMARK_COUNT * LANDMARK_STRIDE);
  for (const [i, f] of [
    ["left_shoulder", 0],
    ["left_elbow", 0.05],
    ["left_wrist", 0.02],
    ["left_hip", 0.5],
    ["left_knee", 0.75],
    ["left_ankle", 1],
  ] as const) {
    a[MEDIAPIPE_POSE_INDEX[i] * LANDMARK_STRIDE] = headX + (feetX - headX) * f;
    a[MEDIAPIPE_POSE_INDEX[i] * LANDMARK_STRIDE + 1] = 0.7;
  }
  return a;
}

describe("placementFor (FR-04 camera position per exercise)", () => {
  it("takes the view from the catalogue: the push-up is side-on only", () => {
    const p = placementFor({ id: "push_up", camera_views: ["side"] });
    expect(p.setup.join(" ")).toMatch(/side/i);
    expect(p.setup.join(" ")).not.toMatch(/front/i);
  });

  it("asks for a low camera and the whole body on the floor for the push-up", () => {
    const text = placementFor({ id: "push_up", camera_views: ["side"] }).setup.join(" ");
    expect(text).toMatch(/floor/i);
    expect(text).toMatch(/whole body|head to (your )?feet/i);
  });

  it("tells the member the first rep may count from the bottom (documented choice)", () => {
    const text = placementFor({ id: "push_up", camera_views: ["side"] }).setup.join(" ");
    expect(text).toMatch(/start (the camera )?(in|from) the (top|plank|starting)/i);
    expect(text).toMatch(/first rep may (be counted|count) from the bottom/i);
  });

  it("keeps the squat's wording when the catalogue view is not supplied", () => {
    const p = placementFor({ id: "bodyweight_squat" });
    expect(p.setup.join(" ")).toMatch(/Stand side-on to the camera, 2–3 m away/);
    expect(p.setup.join(" ")).not.toMatch(/first rep/);
  });

  it("falls back to generic guidance for an exercise it has no copy for", () => {
    const p = placementFor({ id: "nonsense" });
    expect(p.setup.length).toBeGreaterThan(0);
    expect(p.setup.join(" ")).toMatch(/whole body/i);
  });
});

describe("guidance with a placement", () => {
  const push = placementFor({ id: "push_up", camera_views: ["side"] });

  it("tells a member nobody is in view how to set up for a push-up, not a squat", () => {
    const g = guidance(
      tracking({ status: "unreliable", issue: "no_person" }),
      null,
      PUSH_UP_LANDMARKS,
      push,
    );
    expect(g.detail).toMatch(/plank|floor/i);
    expect(g.detail).not.toMatch(/Stand/);
  });

  it("names the arm, not the leg, when the tracker can't see a push-up", () => {
    const g = guidance(
      tracking({ status: "unreliable", issue: "low_visibility" }),
      null,
      PUSH_UP_LANDMARKS,
      push,
    );
    expect(g.title).toMatch(/shoulder, elbow and wrist/);
  });

  it("asks for a side view when the push-up is seen from the front", () => {
    const g = guidance(
      tracking({ status: "unreliable", issue: "unsupported_view" }),
      null,
      PUSH_UP_LANDMARKS,
      push,
    );
    expect(g.title).toBe("Turn side-on");
    expect(g.detail).toMatch(/push-ups are tracked from the side/i);
  });

  it("measures how big a plank is across the picture, not up it", () => {
    // a plank is wide and low: its vertical span is ~0 and must not read as "move closer"
    expect(guidance(tracking(), plank(0.15, 0.85), PUSH_UP_LANDMARKS, push).title).toBe("Tracking");
    expect(guidance(tracking(), plank(0.4, 0.6), PUSH_UP_LANDMARKS, push).title).toMatch(/closer/);
  });

  it("every message still describes the view, never the person", () => {
    for (const issue of [
      "no_person",
      "out_of_frame",
      "low_visibility",
      "unsupported_view",
    ] as const) {
      const g = guidance(tracking({ status: "unreliable", issue }), null, PUSH_UP_LANDMARKS, push);
      expect(`${g.title} ${g.detail}`).not.toMatch(/your (form|technique)|wrong|bad|incorrect/i);
    }
  });
});
