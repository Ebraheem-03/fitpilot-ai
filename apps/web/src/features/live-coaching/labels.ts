import { type LandmarkName, MEDIAPIPE_POSE_INDEX } from "@fitpilot/exercise-contracts";
import { type Placement, placementFor } from "./positioning";
import type { SessionFailure, SessionState } from "./engine/session";
import type { TrackingSnapshot } from "./engine/tracking";
import { LANDMARK_STRIDE } from "./worker/protocol";

export const FAILURE_MESSAGES: Record<SessionFailure, { title: string; detail: string }> = {
  denied: {
    title: "Camera access was blocked.",
    detail:
      "Allow camera access for this site in your browser's address bar or settings, then try again.",
  },
  unsupported: {
    title: "This browser can't use the camera here.",
    detail:
      "Use a current version of Chrome, Edge, Firefox or Safari over a secure (https) connection.",
  },
  no_camera: {
    title: "No camera was found.",
    detail: "Connect a camera, or use a device that has one, then try again.",
  },
  camera_busy: {
    title: "The camera couldn't be started.",
    detail: "Another app or tab may be using it. Close it and try again.",
  },
  camera_lost: {
    title: "The camera stopped.",
    detail: "It was disconnected or access was turned off. Reps after this point weren't counted.",
  },
  model_failed: {
    title: "Tracking couldn't be loaded on this device.",
    detail: "Check your connection and try again. The written steps and 3D demo still work.",
  },
  worker_crashed: {
    title: "Tracking stopped unexpectedly.",
    detail: "This device may be low on memory. Close other tabs and try again.",
  },
};

export interface Guidance {
  tone: "ok" | "warn" | "wait";
  title: string;
  detail: string;
}

/**
 * Placement guidance (FR-04: "guide the member into an appropriate camera position") from what
 * the tracker can and can't see. Describes the camera view, never the person (principle 1).
 */
export function guidance(
  tracking: TrackingSnapshot,
  landmarks: Float32Array | null,
  required: readonly LandmarkName[],
  placement: Placement = placementFor({ id: "bodyweight_squat" }),
): Guidance {
  switch (tracking.issue) {
    case "no_person":
      return {
        tone: "wait",
        title: "Step into view",
        detail: placement.noPerson,
      };
    case "out_of_frame":
      return {
        tone: "warn",
        title: "Part of you is out of the picture",
        detail: placement.outOfFrame,
      };
    case "low_light":
      return {
        tone: "warn",
        title: "It's too dark to track reliably",
        detail: "Turn on a light in front of you, or face a window.",
      };
    case "low_visibility":
      return {
        tone: "warn",
        title: `The tracker can't see your ${placement.visibleParts} clearly`,
        detail: placement.lowVisibility,
      };
    case "unsupported_view":
      return {
        tone: "warn",
        title: "Turn side-on",
        detail: placement.unsupportedView,
      };
    case "no_frames":
      return {
        tone: "warn",
        title: "The camera picture has stopped updating",
        detail:
          "Make sure this tab stays in front and the camera isn't covered or in use elsewhere. If it doesn't recover, stop and start again.",
      };
    case "slow_device":
      return {
        tone: "warn",
        title: "This device is too slow to count reliably",
        detail: "Close other apps and tabs, or try a faster device.",
      };
    case null:
      if (landmarks && bodySpan(landmarks, required, placement.orientation) < 0.35) {
        return {
          tone: "ok",
          title: "Tracking — you could move a little closer",
          detail: "You're small in the picture; closer gives steadier tracking.",
        };
      }
      return { tone: "ok", title: "Tracking", detail: "Reps are being counted." };
  }
}

/**
 * Span of the required landmarks as a fraction of the image: height for an upright exercise,
 * width for one done lying (a plank is wide and low).
 */
function bodySpan(
  landmarks: Float32Array,
  required: readonly LandmarkName[],
  orientation: Placement["orientation"],
): number {
  const axis = orientation === "upright" ? 1 : 0;
  const v = required.map((n) => landmarks[MEDIAPIPE_POSE_INDEX[n] * LANDMARK_STRIDE + axis]!);
  return Math.max(...v) - Math.min(...v);
}

/** Polite live-region text: changes only when something worth announcing changes. */
export function announcement(session: SessionState, tracking: TrackingSnapshot, reps: number) {
  switch (session.status) {
    case "idle":
      return "";
    case "requesting":
      return "Waiting for camera permission.";
    case "loading":
      return "Camera on. Preparing tracking.";
    case "paused":
      return `Paused. ${count(reps)} counted.`;
    case "stopped":
      return `Stopped. Camera off. ${count(reps)} counted.`;
    case "error":
      return ""; // the error panel is role="alert" and announces itself
    case "running":
      return tracking.status === "tracking"
        ? `Tracking. ${count(reps)}.`
        : `Tracking not reliable. Reps paused at ${reps}.`;
  }
}

export const count = (reps: number) => `${reps} ${reps === 1 ? "rep" : "reps"}`;
