# ADR-0015: Biceps curl camera setup: near arm only from the side, and a phone that stays still

- **Status:** accepted (owner decision, 2026-12-14). Curl tracking deferred to M5 (owner decision, 2026-12-15): see [Status / follow-up](#status--follow-up-2026-12-15)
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

**Applied to the labels as rules, not per-clip edits** (on the preserved branch `feat/fr-05-curl-analyzer`, `data/evaluation-fixtures/README.md`, "Pexels biceps curl clips"):

- Rule 1: in a `side` clip, a rep done by the far arm is not a labelled rep. Its span goes into `untrackable_ranges_ms`, so an analyzer that counts or cues it there fails the gate.
- Rule 2: a clip labelled unsupported whose label-time notes describe a moving camera is excluded from the gate set. Its fixture files are not committed, and the README lists it with the reason. Rule 2 covers the refusal set only. Supported clips with slight camera motion (a slow pan or push-in) stay in the counting set, which makes counting harder, not easier.

## Consequences

- The analyzer reports `unsupported_view` for a side view only when the near arm can't be measured; it never counts the far arm from the side.
- FR-04 guidance (S4): the live page must tell a member doing alternating curls from the side to turn and face the camera, and say that a moving phone isn't supported.
- The refusal set is member-producible setups only (24 clips after four batches). The gate's numbers don't change.
- Rule 2 excluded 30 of the 72 captured clips, decided mechanically from the label-time notes (any described camera motion, however slight), not by judging each clip again. Their landmark files remain on the throwaway fixture branches until those are deleted.
- If tracking from a moving camera ever becomes a goal, this ADR is superseded and the excluded clips have to be labelled again with a view per time span.

## Status / follow-up (2026-12-15)

**Live curl tracking is deferred to M5 by owner decision (2026-12-15).** In M4 the biceps curl stays a 3D demo with manually logged sets. The options in front of the owner were: record clips, switch the curl to the full model, or defer.

**Why: the S1 gate can't be met honestly with the footage available.**

- Four Pexels batches (runs 49176062480, 49183081529, 49190422724, 49194481570; 72 clips) were labelled by eye from contact sheets before any landmark file was opened, and these two rules were applied. Gate set: 42 clips, 18 supported (11 front, 7 side) with 80 labelled reps, 24 unsupported.
- Before writing any analyzer, the per-rep trackability of the runtime model was measured: a rep is trackable when at least 80 % of its frames have one arm's shoulder, elbow, wrist and hip at visibility ≥ 0.6 and inside the image. **`pose_landmarker_lite` can track 74 of the 80 reps, so no analyzer can reach recall above 74/80 = 0.925.** The gate needs 0.95.
- All six untrackable reps are in `pexels_33515010`, a dim, side-on clip cropped at the waist, where lite loses the arms (elbow visibility 0.2–0.45, wrist 0.14–0.31, misplaced hips and wrists). `pose_landmarker_full` tracks 5 of those 6 (79/80 = 0.988 overall).
- Four stock batches yielded too few static, well-lit standing curls: most clips were other exercises, close crops, three-quarter views or moving cameras (rule 2 excluded 30 of 72). The fourth batch, picked from preview frames as well-lit static curls, added one usable clip (4 reps).
- No gate, threshold, label or runtime model was changed to get around this.

**Routes for M5** (any one of these, then build the analyzer against the unchanged gate):

1. **Owner recordings:** a phone on a stand at hip height, about 2.5 m away, good light, whole body or mid-thigh up, side view (near arm) and front view, about 10 reps per clip. With 6 reps lite can't track, the set needs at least 120 supported reps, so at least 40 more that lite tracks.
2. **The full model for the curl:** an ADR-0010 change, with its fps and latency cost measured on the benchmark devices.
3. **More stock footage**, labelled the same way. Four batches suggest this is the slowest route.

**Preserved work:** branch [`feat/fr-05-curl-analyzer`](https://github.com/Ebraheem-03/fitpilot-ai/tree/feat/fr-05-curl-analyzer) holds the 42 kept clips (lite and full landmarks), their by-eye labels with both rules applied, `gate.json` (same shape as the squat's: ≥ 20 recorded clips, counting P/R ≥ 0.95, refusal ≥ 0.8, cue false-positive rate ≤ 0.05 on ≥ 50 judged reps), and the fixtures README section with credits and the rule-2 exclusion list. It is not merged. M5 continues from it.
