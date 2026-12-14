# ADR-0012: Vision fixture capture runs in GitHub Actions and lands on throwaway branches

- **Status:** accepted (owner, 2026-12-14), with the amendment that contact sheets of real people go only to a private repository and never to a public branch (see the 2026-12-15 amendment)
- **Date:** 2026-12-12
- **Requirements:** FR-05 (reproducible tests on representative recorded inputs), blueprint §14, principle 5 (no raw video stored)
- **Builds on:** ADR-0010 (pose runtime: fixtures come from the runtime model, auto delegate), M2 S2/S3 capture practice (`data/evaluation-fixtures/README.md`)

## Context

M2 made 25 squat fixtures on the owner's Mac. Claude downloaded Pexels videos by hand into a scratch folder, ran a local `next dev`, drove `/dev/capture` with headless Playwright Chromium, wrote `<clip>.landmarks.json` and 0.2 s frame sheets, labelled the reps by eye from the sheets and deleted the videos.

M4 needs the same for the biceps curl and the push-up (S1, S2: at least 20 recorded clips each), but it runs from cloud sessions. Those sessions can't reach Pexels, have no access to the owner's Mac, and can't download Actions artifacts. They can read branches.

The spike measured the capture path locally (Linux x64, 2 shared cores, Chromium 158 headless shell, `auto` resolved to the CPU delegate, as ADR-0010 predicts for software WebGL):

| Capture                                                               | vs                                      | max \|Δx,y\| | mean \|Δx,y\| | detection mismatches | Squat gate                                     |
| --------------------------------------------------------------------- | --------------------------------------- | ------------ | ------------- | -------------------- | ---------------------------------------------- |
| mannequin side, lite (canvas source)                                  | committed (macOS) `mannequin_side_lite` | 0.026        | 0.001         | 0 / 720              | 5/5 counted, 0 FP, 0 cues (unchanged)          |
| mannequin front, lite                                                 | committed `mannequin_front_lite`        | 0.027        | 0.001         | 0 / 720              | 0 counted (refusal unchanged)                  |
| mannequin side, full                                                  | committed `mannequin_side_full`         | 0.236        | 0.004         | 0 / 720              | 5/5 counted (report only, unchanged)           |
| same mannequin clip as **H.264 mp4** through the file input (CI path) | committed `mannequin_side_lite`         | 0.051        | 0.002         | 0 / 720              | 5/5 counted, 0 FP, 0 cues; `test:vision` green |
| H.264 file path, run 1                                                | run 2, same machine                     | 0.018–0.037  | ≤ 0.001       | 0                    | identical counts                               |

Coordinates are normalised image units. The full model's largest jump is on the far-side heel and foot while the mannequin is mid-squat. Two findings matter:

1. **Seeking a `<video>` is not bit-reproducible.** The canvas source is bit-identical run to run. The file path diverges from a random frame on (113 in one run, 143 in another), because `seeked` doesn't guarantee the new frame was presented before `createImageBitmap(video)` reads it. The landmarker's VIDEO-mode tracking then carries the one-frame difference forward until the next empty frame. The M2 fixtures were made with the same `extract.ts`, so they carry the same jitter. At this size it doesn't change a count.
2. **H.264 decodes in Playwright's Chromium on Linux**, so Pexels mp4 files go into the tool unchanged. No transcode step means no second decoder between the clip and the model.

## Options considered

| Option                                                                                                 | Pros                                                                                                           | Cons                                                                                                                             |
| ------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Keep capturing on the owner's Mac                                                                      | Proven in M2                                                                                                   | Blocks M4 S1/S2 on the owner's time; not reproducible by anyone else                                                             |
| **Actions job drives the real `/dev/capture` headless, pushes outputs to a throwaway branch** (chosen) | Same page, worker, model and fixture builder as the app (ADR-0010); reproducible; readable from cloud sessions | Needs a Pexels API key secret and `contents: write`; frames of stock footage on a public branch; CPU delegate only               |
| Same job, outputs as Actions artifacts                                                                 | Nothing extra in git                                                                                           | Cloud sessions can't download artifacts, so nobody could annotate                                                                |
| Run MediaPipe in Node (tasks-vision without the browser, ffmpeg frames)                                | Faster, no dev server                                                                                          | A different runtime and decoder than the member's browser; breaks "fixtures reflect the runtime model exactly" (ADR-0010)        |
| Transcode to frames with ffmpeg and feed images to the page                                            | Frame-exact, deterministic                                                                                     | A second decode path the app never uses, and more code; the gain (jitter well below what changes a count) doesn't pay for it now |

## Decision

1. **`.github/workflows/vision-capture.yml`, `workflow_dispatch` only.** Inputs: `exercise_id` (choice: the three FR-05 exercises), `video_ids` (comma-separated Pexels ids, at most 30), `models` (default `lite,full`, the M2 convention). Inputs reach scripts only through `env`. `apps/web/scripts/vision-capture.mjs` validates them (numeric ids, known exercise, numeric run id) before they're used in a URL, a path or a branch name.
2. **Download:** the Pexels API (`GET /videos/videos/:id`) with the repository secret `PEXELS_API_KEY`. Rendition: the exact size of a committed fixture of the same clip if Pexels offers it (a re-capture is like for like), otherwise the smallest mp4 whose short side is at least 360 px (the M2 rule). Only `https://videos.pexels.com` links are fetched. Videos stay in `$RUNNER_TEMP` and are deleted at the end, even on failure.
3. **Capture:** `next dev` (as in M2) plus the driver, which operates `/dev/capture` through its visible controls exactly as a person would. `landmarks.json` is the object the tool's download button saves, written byte for byte. The fixture rate is the clip's own rate, rounded, at most 30. `capture/manifest.json` records per clip the rendition, its sha256, the delegate the worker actually ran, frame count, share of frames with a person, and ms per frame.
4. **Contact sheets for annotation:** one frame per 150 ms, taken from the same `<video>` element on the fixture's clock (the time under each frame is a fixture `t_ms`), 8 × 6 per sheet, 240 px long side, JPEG, **no skeleton overlay** (judge from the video only, as in M2). About 30–95 KB per sheet.
5. **Output:** an orphan branch `fixtures/<exercise_id>-<run_id>`, never `main`. Its layout mirrors the repo (`data/evaluation-fixtures/vision/<exercise_id>/*.landmarks.json`, `capture/…`, `README.md`), so `git checkout origin/<branch> -- <path>` drops a file in place. Before pushing, the job allow-lists file names and content types (`image/jpeg`, `application/json`, `text/plain`) and refuses any file over 5 MB. The `GITHUB_TOKEN` is used for that push only. Checkout doesn't persist it.
6. **Re-capture check built in:** when a captured clip already has a committed fixture (the M2 squat set), the job writes `capture/comparison.md` (per-clip deviation) and runs `test:vision` with the re-captures in place, recording pass or fail in `capture/gate.txt`. It reports and never fails the job. This is how S0's question, "does CI capture match local capture?", is answered on real footage.
7. **Labels:** made by a person or by Claude from the sheets, never from landmark traces or analyzer output, with `annotated_by: "claude-visual"` for Claude (initials or a role, never a name). The rules in `data/evaluation-fixtures/README.md` apply unchanged.
8. **The path stays tested on every PR:** `apps/web/tests/e2e/vision-capture.spec.ts` drives `/dev/capture` headless on the mannequin and asserts the result matches the committed fixture (same timeline, ≤ 1 % detection mismatches, max |Δx,y| < 0.1, mean < 0.005) and that the squat analyzer counts exactly as it does on the committed one. The pure helpers (`headless.ts`: input validation, rendition pick, fps, sheet layout, comparison, branch README) are unit-tested.

## Consequences

- **Owner actions before the first run:** create a free Pexels API key and add it as the repository secret `PEXELS_API_KEY`. The workflow can only be dispatched once it's on `main`.
- **Public branch content.** The repo is public, so the sheets are downscaled stills of identifiable people from Pexels videos, visible to anyone while the branch exists. The Pexels licence allows use and modification, forbids redistributing the videos as such, and forbids showing people in a bad light. Annotation sheets on a temporary branch seem within that, but this is a judgement, not legal advice, and GitHub can keep a deleted branch's commits reachable by SHA for a while. Delete each branch once its labels are merged. If that isn't acceptable, switch the sheet output to a private repository, which needs a fine-grained token secret. The landmark files themselves are what M2 already commits.
- **CPU delegate only.** CI fixtures come from the CPU delegate, like the M2 headless captures. GPU-delegate differences stay covered by the benchmark (ADR-0010), not by fixtures.
- **Jitter is accepted, and bounded by tests.** Comparisons use tolerances, never byte equality. A frame-exact seek (`requestVideoFrameCallback`, or WebCodecs) is a follow-up. It would change how new fixtures are made, so it needs a re-capture of the squat set and a gate re-run in the same PR.
- **Toolchain:** the driver runs `headless.ts` through Node's type stripping (Node ≥ 22.18; CI uses Node 22). The workflow is dispatch-only, so changes to it are only exercised by the e2e spec and the next dispatch.
- Not every committed M2 rendition meets the 360 px rule (`pexels_2785531` is 240 × 426). The like-for-like preference in §2 handles re-captures, and new clips follow the rule.

## Amendment, 2026-12-13: capture without a Pexels API key

Pexels paused issuing new API keys, so the repository has no `PEXELS_API_KEY`. The API was only used to look up each video's download address; the files on `videos.pexels.com` are public. Without the secret, `vision-capture.mjs fetch` now reads `data/evaluation-fixtures/pexels-sources.json`, which records for each clip the same fields the API returns (page URL, creator, duration, and one mp4 rendition: the smallest with a short side of at least 360 px, or the rendition of an existing fixture), read from the clip's public Pexels page. Each id must be listed under the exercise being captured, and `pickPexelsFile` still only accepts https links on `videos.pexels.com`. The file holds addresses and credits only, never video. Adding clips means adding entries to that file in a PR. If a key becomes available, the API path is used as before.

## Amendment, 2026-12-14: no write token near untrusted code; pinned actions; checked downloads

The M4 security audit found that `contents: write` covered the whole capture job, and the push step ran repo code (`vision-capture.mjs readme`) with `GITHUB_TOKEN` in its environment. Earlier steps in the same job run untrusted code: pnpm install scripts, `next dev`, and Chromium decoding downloaded videos. Any of them could rewrite the script or shim `git` on `PATH` and push anywhere. The workflow is now split:

1. **`capture` (`contents: read`)** does everything that runs code: install, download, capture, the re-capture check and the branch README. It uploads the output folder as an artifact (1 day retention). The videos stay outside that folder and are deleted, as before.
2. **`publish` (`contents: write`)** checks nothing out and runs no repo code, node or pnpm. It downloads the artifact and checks it with inline shell in the workflow file, treating it as untrusted data. The checks: branch name rebuilt from the validated inputs (`fixtures/` prefix); only regular files and folders, so no symlinks; plain names with no hidden files such as `.git`; a path allow-list (`README.md`, `data/evaluation-fixtures/vision/<exercise_id>/*.landmarks.json`, `capture/{manifest.json,comparison.md,gate.txt}`); at most 5 MB per file; content type `application/json` or `text/plain`. Then it pushes, and the token is used for that push only. The job summaries are unchanged.

**Actions are pinned by full commit SHA**, with the tag in a comment. The SHAs were read from the `Set up job` log of this repository's own runs, where the runner prints the SHA each tag resolved to, because the action repositories weren't reachable from the session.

**Downloads follow redirects by hand.** `fetch` followed redirects by default, so the `videos.pexels.com` check covered only the first hop, and the whole body was read into memory before the size check. `downloadPexelsVideo` in `headless.ts` now fetches with `redirect: "manual"` and checks every `Location` with `pexelsVideoUrl` before requesting it: https only, `videos.pexels.com` only, no credentials, no explicit port, at most 3 redirects. It streams the body and cancels it as soon as it passes `MAX_VIDEO_BYTES`, or before reading anything if `Content-Length` already does. Both helpers are unit-tested with a fake `fetch`. Capture, outputs, the comparison and the gate are unchanged.

## Amendment, 2026-12-15: contact sheets of real people stay private

Contact sheets are frames of identifiable people, so they no longer go to public branches. An Actions artifact isn't private either, because any signed-in GitHub user can download the artifacts of a public repository. (The status line above is left for the owner to set.)

1. Contact sheets of real people go only to a private repository. That needs a fine-grained token secret (`SHEETS_REPO` plus its token), which doesn't exist yet.
2. Until it exists, the workflow doesn't publish sheets anywhere. `capture` runs with `--no-sheets`, so none are rendered or uploaded. `publish` removes any `capture/sheets/` it finds before the allow-list, which no longer admits JPEG. The new input `publish_sheets` defaults to false. With it set to true, the run stops before checkout: with an error if the `SHEETS_REPO` secret is missing, and otherwise because the private push isn't implemented yet. The private push is a follow-up.
3. Landmark JSON files are derived numbers, not images, so they still go to the public `fixtures/*` branch. So do the manifest, the README and the re-capture report.
4. The seven runs before this change pushed sheets to public branches. Those branches are all deleted, but their commits may stay reachable by SHA until GitHub garbage-collects them.

Until the private repository exists, new clips can't be labelled from CI sheets. Label from the video itself, or capture locally with `vision-capture.mjs file`, which still renders sheets on your own machine. This supersedes the sheet parts of Decision §4–§5 and the "Public branch content" consequence.
