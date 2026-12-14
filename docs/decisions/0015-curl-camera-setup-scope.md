# ADR-0015: Biceps curl camera setup: near arm only from the side, and a phone that stays still

- **Status:** accepted (owner decision, 2026-12-14)
- **Date:** 2026-12-14
- **Requirements:** FR-04 (guide the member into a camera position), FR-05 (defined response to missing or unreliable landmarks; tested against annotated examples), principle 3 (unreliable tracking ⇒ say so)
- **Builds on:** ADR-0012 (fixture capture in CI, labels by eye from contact sheets), the M2 squat practice in `data/evaluation-fixtures/README.md`

## Context

M4 S1 adds the dumbbell biceps curl analyzer. Its gate is the squat's shape: at least 20 recorded clips, counting precision and recall ≥ 0.95 on supported setups, refusal ≥ 0.8 on unsupported ones. The blueprint (frozen v1) doesn't say which arm a side view can assess or what camera the member uses, and the first two Pexels batches (42 clips, labelled by eye on 2026-12-14 before any analyzer existed) ran into both questions:

1. **Side view, alternating arms.** In a side-on clip the far arm sits behind the body. The pose model reports its elbow and wrist at a visibility of about 0.2–0.4 (lite) and 0.3–0.6 (full), against about 0.99 for the near arm (`pexels_6980128`, `pexels_4159059`). A person watching the video sees the far forearm and dumbbell, but the analyzer can't measure the far elbow angle. Its reps can only be counted by guessing, which principle 3 forbids.
2. **Moving cameras.** Many stock curl clips use a handheld or orbiting camera: the view sweeps from front through three-quarter to side and back within a set. These clips were labelled unsupported, either because the view kept changing (unsure ⇒ unsupported) or because the moving camera cropped the arm. No per-frame landmark feature separates a curl filmed by an orbiting camera from the same curl filmed from the front. A member props a phone up and doesn't walk around themselves.

The owner reviewed both questions with the options and trade-offs on 2026-12-14.

## Options considered

| Question          | Option                                                                                               | Pros                                                         | Cons                                                                                                     |
| ----------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| 1. side, far arm  | Count both arms from the side                                                                        | Matches what a person sees                                   | The far elbow isn't measured: counting it means guessing (principle 3)                                   |
|                   | **Near arm only from the side; both arms from the front** (chosen)                                   | Only measured angles are counted and coached; honest refusal | Alternating curls filmed from the side lose half their reps, so the app has to steer the member to front |
|                   | Front view only                                                                                      | Simplest                                                     | Drops the side view, the better view for "elbows drifting forward" and swing                             |
| 2. moving cameras | Keep them as refusal cases                                                                           | Harder test                                                  | Tests a setup no member produces, and tunes the view check to stock-footage camerawork                   |
|                   | **Out of scope: removed from the refusal set, replaced by member-producible refusal cases** (chosen) | The refusal gate measures the setups the app will meet       | Needs new refusal clips (seated curls, close crops, other arm exercises, cable curls)                    |

## Decision

1. **Side view counts and coaches the near arm only.** In a side view, only the arm facing the camera is counted and coached. The far arm is not trackable from the side. The app tells the member to film from the front for alternating curls. **Front view counts both arms.**
2. **The app assumes a phone that stays still.** Handheld, orbiting, panning, tilting or pushing-in cameras are out of scope for the curl. Clips filmed that way leave the refusal set. They are replaced with refusal cases a member could produce with a fixed phone: seated curls, crops too close to see the arm, other arm exercises (lateral and front raises, presses, rows) and cable curls.

**Applied to the labels as rules, not per-clip edits** (`data/evaluation-fixtures/README.md`, "Biceps curl"):

- Rule 1: in a `side` clip, a rep done by the far arm is not a labelled rep. Its span goes into `untrackable_ranges_ms`, so an analyzer that counts or cues it there fails the gate.
- Rule 2: a clip labelled unsupported whose label-time notes describe a moving camera is excluded from the gate set. Its fixture files are not committed, and the README lists it with the reason. Rule 2 covers the refusal set only. Supported clips with slight camera motion (a slow pan or push-in) stay in the counting set, which makes counting harder, not easier.

## Consequences

- The analyzer reports `unsupported_view` for a side view only when the near arm can't be measured; it never counts the far arm from the side.
- FR-04 guidance (S4): the live page must tell a member doing alternating curls from the side to turn and face the camera, and say that a moving phone isn't supported.
- The refusal gate now rests on fewer clips until the member-producible refusal batch (PR #85) lands. The gate's numbers don't change.
- Sixteen captured clips are excluded by rule 2, decided mechanically from the label-time notes (any described camera motion, however slight), not by judging each clip again. Their landmark files remain on the throwaway fixture branches until those are deleted.
- If tracking from a moving camera ever becomes a goal, this ADR is superseded and the excluded clips have to be labelled again with a view per time span.
