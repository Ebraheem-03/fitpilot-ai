/**
 * Pure helpers for the headless capture driver (`apps/web/scripts/vision-capture.mjs`, run by
 * `.github/workflows/vision-capture.yml`, ADR-0012). No DOM, no Node APIs and no runtime imports,
 * so Node runs this file directly (type stripping) and Vitest tests it.
 *
 * Everything here that reads a workflow input validates it before it reaches a shell, a URL or a
 * branch name.
 */

/** Exercises `/dev/capture` can label: the three initial exercises of FR-05. */
export const CAPTURE_EXERCISE_IDS = [
  "bodyweight_squat",
  "dumbbell_biceps_curl",
  "push_up",
] as const;
export type CaptureExerciseId = (typeof CAPTURE_EXERCISE_IDS)[number];

export type CaptureModel = "lite" | "full";

/** One run downloads and extracts this many videos at most (runner time, Pexels rate limit). */
export const MAX_CLIPS_PER_RUN = 30;

export function parseExerciseId(input: string): CaptureExerciseId {
  const id = input.trim();
  const known = CAPTURE_EXERCISE_IDS.find((e) => e === id);
  if (!known) {
    throw new Error(
      `"${id}" is not a capture exercise (expected one of ${CAPTURE_EXERCISE_IDS.join(", ")})`,
    );
  }
  return known;
}

/** "1, 2 3" → ["1", "2", "3"]: numeric ids only, deduplicated, in input order. */
export function parseVideoIds(input: string): string[] {
  const parts = input.split(/[\s,]+/).filter(Boolean);
  if (parts.length === 0) throw new Error("give at least one Pexels video id");
  for (const p of parts) {
    if (!/^[1-9][0-9]{0,11}$/.test(p)) throw new Error(`"${p}" is not a Pexels video id`);
  }
  const ids = [...new Set(parts)];
  if (ids.length > MAX_CLIPS_PER_RUN) {
    throw new Error(`at most ${MAX_CLIPS_PER_RUN} videos per run (got ${ids.length})`);
  }
  return ids;
}

/** "full, lite" → ["lite", "full"]. The runtime model (lite) always runs first. */
export function parseModels(input: string): CaptureModel[] {
  const parts = input.split(/[\s,]+/).filter(Boolean);
  if (parts.length === 0) throw new Error("give at least one model (lite, full)");
  for (const p of parts) {
    if (p !== "lite" && p !== "full") throw new Error(`"${p}" is not a pose model (lite, full)`);
  }
  return (["lite", "full"] as const).filter((m) => parts.includes(m));
}

/** M2 naming: `pexels_<id>` is the lite (runtime) capture, `pexels_<id>_full` the full model. */
export function clipIdFor(videoId: string, model: CaptureModel): string {
  return model === "lite" ? `pexels_${videoId}` : `pexels_${videoId}_full`;
}

export function fixturesBranch(exerciseId: string, runId: string): string {
  const exercise = parseExerciseId(exerciseId);
  if (!/^[0-9]+$/.test(runId)) throw new Error(`"${runId}" is not a workflow run id`);
  return `fixtures/${exercise}-${runId}`;
}

/** The subset of a Pexels API video (GET /videos/videos/:id) that the picker reads. */
export interface PexelsVideo {
  id: number;
  url?: string;
  duration?: number;
  user?: { name?: string; url?: string };
  video_files: {
    quality?: string | null;
    file_type?: string | null;
    width?: number | null;
    height?: number | null;
    fps?: number | null;
    link: string;
  }[];
}

/**
 * A Pexels video recorded in `data/evaluation-fixtures/pexels-sources.json`, for runs without a
 * PEXELS_API_KEY (ADR-0012 amendment, Dec 2026: new Pexels API keys were paused). Entries hold the
 * same fields as the API answer, read from each clip's public page. The id must be listed under
 * the exercise being captured; file links are still checked by `pickPexelsFile`.
 */
export function pexelsSourceFor(json: string, exerciseId: string, videoId: string): PexelsVideo {
  const exercise = parseExerciseId(exerciseId);
  const id = parseVideoIds(videoId)[0];
  const doc = JSON.parse(json) as { videos?: unknown };
  if (!Array.isArray(doc.videos)) throw new Error("pexels sources: expected a `videos` array");
  const found = doc.videos.find(
    (v): v is Record<string, unknown> =>
      typeof v === "object" && v !== null && String((v as { id?: unknown }).id) === id,
  );
  if (!found) throw new Error(`video ${id} is not in the Pexels sources file`);
  if (found.exercise_id !== exercise) {
    throw new Error(`video ${id} is recorded for ${String(found.exercise_id)}, not ${exercise}`);
  }
  if (typeof found.id !== "number" || !Array.isArray(found.video_files)) {
    throw new Error(`video ${id}: malformed entry in the Pexels sources file`);
  }
  const user = found.user as { name?: unknown } | undefined;
  return {
    id: found.id,
    url: typeof found.url === "string" ? found.url : undefined,
    duration: typeof found.duration === "number" ? found.duration : undefined,
    user: typeof user?.name === "string" ? { name: user.name } : undefined,
    video_files: found.video_files.map((f: Record<string, unknown>) => ({
      quality: typeof f.quality === "string" ? f.quality : null,
      file_type: typeof f.file_type === "string" ? f.file_type : null,
      width: typeof f.width === "number" ? f.width : null,
      height: typeof f.height === "number" ? f.height : null,
      fps: typeof f.fps === "number" ? f.fps : null,
      link: typeof f.link === "string" ? f.link : "",
    })),
  };
}

export interface PickedFile {
  link: string;
  width: number;
  height: number;
  fps: number;
}

const MIN_SHORT_SIDE = 360;

function isPexelsVideoHost(link: string): boolean {
  try {
    pexelsVideoUrl(link);
    return true;
  } catch {
    return false;
  }
}

/** A download follows at most this many redirects, each one checked by `pexelsVideoUrl`. */
export const MAX_DOWNLOAD_REDIRECTS = 3;

const PEXELS_VIDEO_HOST = "videos.pexels.com";

/**
 * `link` (a file link, or a redirect's Location resolved against `base`) as an absolute URL, if it
 * is https on Pexels' video host with no credentials and no explicit port. Throws otherwise.
 */
export function pexelsVideoUrl(link: string | null | undefined, base?: string): string {
  let url: URL | null = null;
  try {
    if (link) url = new URL(link, base);
  } catch {
    url = null;
  }
  if (
    !url ||
    url.protocol !== "https:" ||
    url.hostname !== PEXELS_VIDEO_HOST ||
    url.port !== "" ||
    url.username !== "" ||
    url.password !== ""
  ) {
    throw new Error(
      `refusing to download ${JSON.stringify(link ?? null)}: only https://${PEXELS_VIDEO_HOST} is allowed`,
    );
  }
  return url.href;
}

/**
 * Reads a response body into memory, giving up (and cancelling the stream) as soon as it passes
 * `maxBytes`, or before reading anything if the declared Content-Length already does.
 */
export async function readBodyCapped(
  body: ReadableStream<Uint8Array> | null,
  maxBytes: number,
  declaredLength: string | null,
): Promise<Uint8Array> {
  if (!body) throw new Error("the response has no body");
  const declared = declaredLength === null ? NaN : Number(declaredLength);
  if (Number.isFinite(declared) && declared > maxBytes) {
    await body.cancel().catch(() => undefined);
    throw new Error(`the response declares ${declared} bytes, more than ${maxBytes} bytes`);
  }
  const reader = body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel().catch(() => undefined);
        throw new Error(`the response is more than ${maxBytes} bytes`);
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    bytes.set(c, offset);
    offset += c.byteLength;
  }
  return bytes;
}

const REDIRECT_STATUSES = new Set([301, 302, 303, 307, 308]);

/**
 * Downloads a Pexels video file. Redirects are followed by hand so every hop is checked by
 * `pexelsVideoUrl` before it is requested (fetch's own `follow` would only let us check the first
 * link), and the body is read with a byte cap.
 */
export async function downloadPexelsVideo(
  link: string,
  opts: {
    fetch: typeof fetch;
    maxBytes: number;
    signal?: AbortSignal;
    maxRedirects?: number;
  },
): Promise<{ bytes: Uint8Array; url: string; redirects: number }> {
  const maxRedirects = opts.maxRedirects ?? MAX_DOWNLOAD_REDIRECTS;
  let url = pexelsVideoUrl(link);
  for (let redirects = 0; ; redirects++) {
    const res = await opts.fetch(url, { redirect: "manual", signal: opts.signal });
    if (REDIRECT_STATUSES.has(res.status)) {
      await res.body?.cancel().catch(() => undefined);
      if (redirects >= maxRedirects) {
        throw new Error(`more than ${maxRedirects} redirects downloading ${link}`);
      }
      url = pexelsVideoUrl(res.headers.get("location"), url);
      continue;
    }
    if (!res.ok) {
      await res.body?.cancel().catch(() => undefined);
      throw new Error(`download of ${url} → HTTP ${res.status}`);
    }
    const bytes = await readBodyCapped(res.body, opts.maxBytes, res.headers.get("content-length"));
    return { bytes, url, redirects };
  }
}

/**
 * The rendition to download: the exact size of an existing fixture when one is given and offered
 * (a re-capture is then like for like), otherwise the smallest mp4 whose short side is at least
 * 360 px (the M2 rule in data/evaluation-fixtures/README.md). Only Pexels' video host, over https.
 */
export function pickPexelsFile(
  video: PexelsVideo,
  prefer?: { width: number; height: number },
): PickedFile {
  const usable = video.video_files.flatMap((f) => {
    const { width, height } = f;
    if (!width || !height || width <= 0 || height <= 0) return [];
    if (f.file_type !== "video/mp4" || !isPexelsVideoHost(f.link)) return [];
    return [{ ...f, width, height }];
  });
  const exact =
    prefer && usable.find((f) => f.width === prefer.width && f.height === prefer.height);
  const big = usable
    .filter((f) => Math.min(f.width, f.height) >= MIN_SHORT_SIDE)
    .sort((a, b) => a.width * a.height - b.width * b.height);
  const chosen = exact ?? big[0];
  if (!chosen) {
    throw new Error(
      usable.length === 0
        ? `video ${video.id}: no usable mp4 on videos.pexels.com`
        : `video ${video.id}: no mp4 with a short side ≥ ${MIN_SHORT_SIDE} px`,
    );
  }
  return {
    link: chosen.link,
    width: chosen.width,
    height: chosen.height,
    fps: captureFps(chosen.fps, chosen.link),
  };
}

/** Fixture rate = the clip's own rate, rounded, at most 30 (the runtime's ceiling). */
export function captureFps(fps: number | null | undefined, link: string): number {
  let native = fps && Number.isFinite(fps) && fps > 0 ? fps : NaN;
  if (Number.isNaN(native)) {
    const m = /_(\d+(?:\.\d+)?)fps\.mp4$/.exec(link);
    if (m) native = Number(m[1]);
  }
  if (!(native > 0)) throw new Error(`no frame rate for ${link}`);
  return Math.min(30, Math.round(native));
}

export interface SheetPlan {
  cols: number;
  rows: number;
  thumbWidth: number;
  thumbHeight: number;
  /** label strip under each thumbnail (the frame's t_ms) */
  labelHeight: number;
  stepMs: number;
  pages: { frames: { tMs: number; col: number; row: number }[] }[];
}

const even = (n: number) => Math.max(2, 2 * Math.round(n / 2));

/**
 * Contact sheets for annotating by eye: one frame per `stepMs` on the fixture's clock (the same
 * seek the extractor uses, so a time read off a sheet is a fixture time), `cols × rows` per sheet,
 * thumbnails with a 240 px long side.
 */
export function planContactSheets(input: {
  durationMs: number;
  width: number;
  height: number;
  stepMs?: number;
  cols?: number;
  rows?: number;
  longSide?: number;
}): SheetPlan {
  const { durationMs, width, height } = input;
  const stepMs = input.stepMs ?? 150;
  const cols = input.cols ?? 8;
  const rows = input.rows ?? 6;
  const longSide = input.longSide ?? 240;
  if (!(durationMs > 0) || !(width > 0) || !(height > 0) || !(stepMs > 0)) {
    throw new Error("contact sheets need a clip with a length and a size");
  }
  const scale = longSide / Math.max(width, height);
  const perPage = cols * rows;
  const pages: SheetPlan["pages"] = [];
  for (let i = 0; i * stepMs < durationMs; i++) {
    const slot = i % perPage;
    if (slot === 0) pages.push({ frames: [] });
    pages.at(-1)!.frames.push({
      tMs: i * stepMs,
      col: slot % cols,
      row: Math.floor(slot / cols),
    });
  }
  return {
    cols,
    rows,
    thumbWidth: even(width * scale),
    thumbHeight: even(height * scale),
    labelHeight: 14,
    stepMs,
    pages,
  };
}

/** What `vision-capture.mjs capture` writes to capture/manifest.json (the parts the README reads). */
export interface CaptureManifest {
  exercise_id: string;
  models: CaptureModel[];
  environment: { chromium: string; platform: string; arch: string; cpus: number };
  clips: {
    video_id: string;
    page_url: string;
    creator: string | null;
    file: { width: number; height: number; fps: number };
  }[];
  captures: {
    video_id: string;
    clip_id: string;
    model: CaptureModel;
    delegate: string | null;
    frames: number;
    person_ratio: number;
    ms_per_frame: number;
    sheets?: string[];
  }[];
}

const cell = (s: string | null | undefined) =>
  (s ?? "unknown").replace(/[|\r\n]+/g, (m) => (m.includes("|") ? "/" : " "));

/** README.md at the root of a `fixtures/<exercise>-<run>` branch. */
export function fixturesReadme(
  manifest: CaptureManifest,
  run: { branch: string; runUrl: string; commit: string; gate: "pass" | "fail" | null },
): string {
  const dir = `data/evaluation-fixtures/vision/${manifest.exercise_id}`;
  const env = manifest.environment;
  const delegates = [...new Set(manifest.captures.map((c) => c.delegate ?? "unknown"))].join(", ");
  const hasSheets = manifest.captures.some((c) => (c.sheets ?? []).length > 0);
  const lines = [
    `# Vision capture: ${manifest.exercise_id}`,
    "",
    `Generated by \`.github/workflows/vision-capture.yml\` (FR-05, ADR-0012) in [this run](${run.runUrl}) from commit \`${run.commit}\`.`,
    `Chromium ${env.chromium}, ${env.platform} ${env.arch}, ${env.cpus} CPUs, delegate ${delegates}, models ${manifest.models.join(", ")}.`,
    "",
    `**A throwaway branch: never merge it.** Take the landmark files you need into a normal PR, annotate them, then delete \`${run.branch}\`. The videos were deleted with the runner; ${hasSheets ? "only derived numbers and downscaled contact sheets are here." : "only derived numbers are here."}`,
    "",
    "## Clips",
    "",
    "| fixture | Pexels video | creator | rendition | frames | person in frame | ms/frame |",
    "| ------- | ------------ | ------- | --------- | ------ | --------------- | -------- |",
  ];
  for (const c of manifest.captures) {
    const clip = manifest.clips.find((v) => v.video_id === c.video_id);
    const video = clip ? `[${clip.video_id}](${clip.page_url})` : c.video_id;
    const rendition = clip ? `${clip.file.width}×${clip.file.height} @ ${clip.file.fps} fps` : "";
    lines.push(
      `| \`${c.clip_id}\` | ${video} | ${cell(clip?.creator)} | ${rendition} | ${c.frames} | ${Math.round(c.person_ratio * 100)} % | ${c.ms_per_frame} |`,
    );
  }
  lines.push(
    "",
    "## Use",
    "",
    "Copy a landmark file into your branch at the path the regression test reads:",
    "",
    "```sh",
    `git fetch origin ${run.branch}`,
    ...manifest.captures.map(
      (c) => `git checkout origin/${run.branch} -- ${dir}/${c.clip_id}.landmarks.json`,
    ),
    "```",
    "",
    hasSheets
      ? "Then label each clip by eye from its contact sheets (one frame per 150 ms; the time under each frame is the fixture's `t_ms`), following `data/evaluation-fixtures/README.md`. Never derive labels from landmark traces or analyzer output."
      : "Then label each clip by eye from the video, following `data/evaluation-fixtures/README.md`. Never derive labels from landmark traces or analyzer output. Contact sheets are not on this branch: frames of real people never go to a public branch (ADR-0012, amendment of 2026-12-15).",
    "",
    ...manifest.captures.flatMap((c) =>
      (c.sheets ?? []).map((s) => `- \`${c.clip_id}\`: \`capture/sheets/${s}\``),
    ),
  );
  if (run.gate) {
    lines.push(
      "",
      "## Re-capture check",
      "",
      `These clips already have committed fixtures. \`capture/comparison.md\` compares each re-capture with the committed one, and \`capture/gate.txt\` holds \`pnpm --filter @fitpilot/exercise-rules test:vision\` with the re-captures in place: **${run.gate}**.`,
    );
  }
  lines.push(
    "",
    "Videos: [Pexels licence](https://www.pexels.com/license/). Credit is given above; the videos themselves are not redistributed.",
    "",
  );
  return lines.join("\n");
}

/** Structural view of a `LandmarkFixture` (kept import-free so Node can run this file). */
export interface FixtureFrames {
  landmark_names: readonly string[];
  frames: readonly { t_ms: number; p: readonly number[] | null }[];
}

export interface FixtureComparison {
  framesRef: number;
  framesCandidate: number;
  /** both fixtures have the same list of t_ms */
  sameTimeline: boolean;
  /** frames present (by t_ms) in both */
  framesCompared: number;
  personRef: number;
  personCandidate: number;
  /** frames where exactly one of the two detected a person */
  detectionMismatch: number;
  bothDetected: number;
  /** over frames where both detected a person; x and y are normalised image coordinates */
  maxAbsXY: number;
  meanAbsXY: number;
  maxAbsZ: number;
  maxAbsVisibility: number;
  worst: { t_ms: number; landmark: string } | null;
}

/** How far a re-capture is from a reference capture of the same clip. */
export function compareFixtures(
  reference: FixtureFrames,
  candidate: FixtureFrames,
): FixtureComparison {
  const names = reference.landmark_names;
  if (
    names.length !== candidate.landmark_names.length ||
    names.some((n, i) => candidate.landmark_names[i] !== n)
  ) {
    throw new Error("the fixtures have different landmark layouts");
  }
  const stride = 4;
  const byT = new Map(candidate.frames.map((f) => [f.t_ms, f.p]));
  const report: FixtureComparison = {
    framesRef: reference.frames.length,
    framesCandidate: candidate.frames.length,
    sameTimeline:
      reference.frames.length === candidate.frames.length &&
      reference.frames.every((f, i) => candidate.frames[i]!.t_ms === f.t_ms),
    framesCompared: 0,
    personRef: reference.frames.filter((f) => f.p).length,
    personCandidate: candidate.frames.filter((f) => f.p).length,
    detectionMismatch: 0,
    bothDetected: 0,
    maxAbsXY: 0,
    meanAbsXY: 0,
    maxAbsZ: 0,
    maxAbsVisibility: 0,
    worst: null,
  };
  let sumXY = 0;
  let nXY = 0;
  for (const f of reference.frames) {
    if (!byT.has(f.t_ms)) continue;
    report.framesCompared++;
    const a = f.p;
    const b = byT.get(f.t_ms) ?? null;
    if (!a || !b) {
      if (a || b) report.detectionMismatch++;
      continue;
    }
    report.bothDetected++;
    for (let l = 0; l < names.length; l++) {
      const o = l * stride;
      for (const k of [0, 1]) {
        const d = Math.abs(a[o + k]! - b[o + k]!);
        sumXY += d;
        nXY++;
        if (d > report.maxAbsXY) {
          report.maxAbsXY = d;
          report.worst = { t_ms: f.t_ms, landmark: names[l]! };
        }
      }
      report.maxAbsZ = Math.max(report.maxAbsZ, Math.abs(a[o + 2]! - b[o + 2]!));
      report.maxAbsVisibility = Math.max(report.maxAbsVisibility, Math.abs(a[o + 3]! - b[o + 3]!));
    }
  }
  report.meanAbsXY = nXY ? sumXY / nXY : 0;
  return report;
}
