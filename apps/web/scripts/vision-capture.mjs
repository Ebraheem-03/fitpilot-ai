#!/usr/bin/env node
// Headless driver for /dev/capture (FR-05, M4 S0, ADR-0012). It runs the same page, worker, model
// and fixture builder as a person using the tool, so a landmarks.json written here is the one the
// "Download landmarks.json" button would save. Used by .github/workflows/vision-capture.yml.
//
//   fetch      --exercise <id> --ids "1,2" --out <dir>          Pexels → <dir>/pexels_<id>.mp4 + clips.json
//   capture    --base <url> --exercise <id> --clips <clips.json> --models lite,full --out <dir> [--no-sheets]
//   file       --base <url> --exercise <id> --video <file> --clip-id <id> --model lite --fps 30 --out <dir> [--no-sheets]
//   mannequin  --base <url> --view side|front --loops 6 --hidden 3 --model lite --clip-id <id> --out <dir>
//   compare    --reference <dir> --candidate <dir> [--markdown <file>]
//   branch     --exercise <id> --run-id <n>                     prints fixtures/<exercise>-<run>
//   readme     --out <dir> --run-id <n> --run-url <url> --commit <sha> [--gate pass|fail]
//
// Output layout (= the fixtures branch): data/evaluation-fixtures/vision/<exercise>/*.landmarks.json,
// capture/manifest.json, capture/sheets/*.jpg, README.md.
//
// Common: --chromium <path> (or CAPTURE_CHROMIUM) launches that Chromium instead of Playwright's.
// Videos are written only where --out points (the workflow uses $RUNNER_TEMP, outside the repo).
// Needs Node ≥ 22.18 (runs ../src/…/headless.ts through type stripping).
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { cpus } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import {
  captureFps,
  clipIdFor,
  compareFixtures,
  downloadPexelsVideo,
  fixturesBranch,
  fixturesReadme,
  parseExerciseId,
  parseModels,
  parseVideoIds,
  pexelsSourceFor,
  pickPexelsFile,
  planContactSheets,
} from "../src/features/live-coaching/capture/headless.ts";

const here = dirname(fileURLToPath(import.meta.url));
const FIXTURES = resolve(here, "../../../data/evaluation-fixtures/vision");
const PEXELS_SOURCES = resolve(here, "../../../data/evaluation-fixtures/pexels-sources.json");
const MAX_VIDEO_BYTES = 150 * 1024 * 1024;

const [command, ...rest] = process.argv.slice(2);
const { values: args } = parseArgs({
  args: rest,
  options: {
    exercise: { type: "string" },
    ids: { type: "string" },
    out: { type: "string" },
    base: { type: "string", default: "http://localhost:3200" },
    clips: { type: "string" },
    models: { type: "string", default: "lite" },
    "no-sheets": { type: "boolean", default: false },
    chromium: { type: "string" },
    view: { type: "string", default: "side" },
    loops: { type: "string", default: "6" },
    hidden: { type: "string", default: "" },
    model: { type: "string", default: "lite" },
    "clip-id": { type: "string" },
    reference: { type: "string" },
    candidate: { type: "string" },
    markdown: { type: "string" },
    video: { type: "string" },
    fps: { type: "string" },
    "run-id": { type: "string" },
    "run-url": { type: "string" },
    commit: { type: "string" },
    gate: { type: "string" },
  },
});

const need = (name) => {
  const v = args[name];
  if (v === undefined || v === "") throw new Error(`--${name} is required for "${command}"`);
  return v;
};
const sha256 = (buf) => createHash("sha256").update(buf).digest("hex");
const log = (...m) => console.log(`[vision-capture]`, ...m);

// ---------------------------------------------------------------------------------------------
// fetch: Pexels API (or the committed sources file) → mp4 files (never inside the repo) + clips.json
// ---------------------------------------------------------------------------------------------
async function fetchPexels() {
  const exercise = parseExerciseId(need("exercise"));
  const ids = parseVideoIds(need("ids"));
  const out = resolve(need("out"));
  const key = process.env.PEXELS_API_KEY;
  // Without a key, ids are looked up in the committed sources file (ADR-0012 amendment).
  const sources = key ? null : readFileSync(PEXELS_SOURCES, "utf8");
  if (!key) log("PEXELS_API_KEY not set: using data/evaluation-fixtures/pexels-sources.json");
  mkdirSync(out, { recursive: true });
  const clips = [];
  for (const id of ids) {
    let video;
    if (key) {
      const res = await fetch(`https://api.pexels.com/videos/videos/${id}`, {
        headers: { Authorization: key },
        signal: AbortSignal.timeout(30_000),
      });
      if (!res.ok) throw new Error(`Pexels API: video ${id} → HTTP ${res.status}`);
      video = await res.json();
    } else {
      video = pexelsSourceFor(sources, exercise, id);
    }
    if (String(video.id) !== id) throw new Error(`Pexels answered video ${video.id} for ${id}`);
    // a re-capture of a committed clip downloads the same rendition, so the comparison is fair
    const existing = join(FIXTURES, exercise, `${clipIdFor(id, "lite")}.landmarks.json`);
    const prefer = existsSync(existing)
      ? JSON.parse(readFileSync(existing, "utf8")).source
      : undefined;
    const file = pickPexelsFile(video, prefer);
    // every redirect hop is checked against videos.pexels.com, and the body is capped while read
    const dl = await downloadPexelsVideo(file.link, {
      fetch,
      maxBytes: MAX_VIDEO_BYTES,
      signal: AbortSignal.timeout(180_000),
    }).catch((error) => {
      throw new Error(`video ${id}: ${error instanceof Error ? error.message : String(error)}`);
    });
    const buf = Buffer.from(dl.bytes.buffer, dl.bytes.byteOffset, dl.bytes.byteLength);
    const path = join(out, `pexels_${id}.mp4`);
    writeFileSync(path, buf);
    clips.push({
      video_id: id,
      page_url: video.url ?? `https://www.pexels.com/video/${id}/`,
      creator: video.user?.name ?? null,
      duration_s: video.duration ?? null,
      file: { ...file, bytes: buf.length, sha256: sha256(buf) },
      same_rendition_as_committed: Boolean(
        prefer && prefer.width === file.width && prefer.height === file.height,
      ),
      path,
    });
    log(
      `fetched ${id}: ${file.width}×${file.height} @ ${file.fps} fps, ${buf.length} bytes, ${dl.redirects} redirect(s)`,
    );
  }
  writeFileSync(join(out, "clips.json"), JSON.stringify({ exercise_id: exercise, clips }, null, 2));
}

// ---------------------------------------------------------------------------------------------
// browser helpers: drive /dev/capture like a person would
// ---------------------------------------------------------------------------------------------
/** a Chromium binary to use instead of Playwright's own (local runs; CI installs Playwright's) */
const chromiumPath = args.chromium ?? process.env.CAPTURE_CHROMIUM;

async function launch() {
  const { chromium } = await import("@playwright/test");
  const browser = await chromium.launch(
    chromiumPath ? { executablePath: resolve(chromiumPath) } : {},
  );
  return browser;
}

/** A control of the tool by role and exact accessible name (the names a person sees). */
const field = (page, role, name) => page.getByRole(role, { name, exact: true });

async function openTool(browser) {
  const page = await browser.newPage();
  page.on("pageerror", (e) => log("pageerror:", e.message));
  // the first request compiles the dev route; a cold CI runner can take a while
  await page.goto(`${args.base}/dev/capture`, { timeout: 240_000 });
  await field(page, "combobox", "Exercise").waitFor({ timeout: 120_000 });
  return page;
}

/** Clicks Extract and waits for the tool to finish; returns window.__capture. */
async function extract(page, timeoutMs) {
  const started = Date.now();
  await page.getByRole("button", { name: "Extract landmarks" }).click();
  await page.waitForFunction(
    () => ["done", "error"].includes(window.__capture?.status ?? ""),
    undefined,
    { timeout: timeoutMs, polling: 500 },
  );
  const state = await page.evaluate(() => window.__capture);
  if (state.status !== "done") {
    const message = await page
      .locator("p.text-red-700")
      .textContent()
      .catch(() => "");
    throw new Error(`extraction failed: ${message || "unknown error"}`);
  }
  return { ...state, extractMs: Date.now() - started };
}

/**
 * Output layout = the fixtures branch layout: landmark files at the path the regression test
 * reads, everything else under capture/.
 */
const fixtureDir = (out, exerciseId) => join(out, "data/evaluation-fixtures/vision", exerciseId);
const captureDir = (out) => join(out, "capture");

function writeFixture(out, exerciseId, fixture) {
  const dir = fixtureDir(out, exerciseId);
  mkdirSync(dir, { recursive: true });
  // byte-for-byte what the tool's download button saves (JSON.stringify, minified)
  writeFileSync(join(dir, `${fixture.clip_id}.landmarks.json`), JSON.stringify(fixture));
}

/** Contact sheets from the tool's own <video> (no skeleton overlay: annotate from video only). */
async function renderSheets(page, plan) {
  return page.evaluate(async (plan) => {
    const video = document.querySelector("video");
    const seek = (t) =>
      new Promise((resolve, reject) => {
        if (Math.abs(video.currentTime - t) < 1e-6 && video.readyState >= 2) return resolve();
        video.addEventListener("seeked", () => resolve(), { once: true });
        video.addEventListener("error", () => reject(new Error("seek failed")), { once: true });
        video.currentTime = t;
      });
    const cellW = plan.thumbWidth;
    const cellH = plan.thumbHeight + plan.labelHeight;
    const sheets = [];
    for (const sheet of plan.pages) {
      const rows = Math.ceil(sheet.frames.length / plan.cols);
      const canvas = document.createElement("canvas");
      canvas.width = plan.cols * cellW;
      canvas.height = rows * cellH;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.font = "11px monospace";
      ctx.textBaseline = "top";
      for (const f of sheet.frames) {
        await seek(f.tMs / 1000);
        const x = f.col * cellW;
        const y = f.row * cellH;
        ctx.drawImage(video, x, y, plan.thumbWidth, plan.thumbHeight);
        ctx.fillStyle = "#fff";
        ctx.fillText(`${f.tMs} ms`, x + 2, y + plan.thumbHeight + 1);
      }
      sheets.push(canvas.toDataURL("image/jpeg", 0.75).split(",")[1]);
    }
    return sheets;
  }, plan);
}

async function browserInfo(browser) {
  return {
    chromium: browser.version(),
    platform: process.platform,
    arch: process.arch,
    cpus: cpus().length,
  };
}

// ---------------------------------------------------------------------------------------------
// capture: every clip × model through /dev/capture
// ---------------------------------------------------------------------------------------------
/** One video file, one model → <out>/vision/<exercise>/<clipId>.landmarks.json (+ sheets). */
async function captureOne(browser, { exercise, path, clipId, model, fps, out, sheetsBase }) {
  const page = await openTool(browser);
  await field(page, "combobox", "Exercise").selectOption(exercise);
  await field(page, "combobox", "Source").selectOption("file");
  await page.locator('input[type="file"]').setInputFiles(path);
  await page.waitForFunction(
    () => {
      const v = document.querySelector("video");
      return v && v.readyState >= 2 && Number.isFinite(v.duration);
    },
    undefined,
    { timeout: 60_000 },
  );
  const durationMs = await page.evaluate(() => document.querySelector("video").duration * 1000);
  await field(page, "textbox", "Clip id").fill(clipId);
  await field(page, "combobox", "Model").selectOption(model);
  await field(page, "spinbutton", "fps").fill(String(fps));
  // ~0.5 s per frame is far beyond CPU inference on a runner; it only catches a hang
  const state = await extract(page, Math.max(300_000, (durationMs / 1000) * fps * 500));
  writeFixture(out, exercise, state.fixture);
  const frames = state.fixture.frames;
  const result = {
    clip_id: clipId,
    model,
    delegate: state.delegate,
    fps,
    width: state.fixture.source.width,
    height: state.fixture.source.height,
    frames: frames.length,
    person_ratio: Number((frames.filter((f) => f.p).length / frames.length).toFixed(3)),
    extract_ms: state.extractMs,
    ms_per_frame: Number((state.extractMs / frames.length).toFixed(1)),
  };
  if (sheetsBase) {
    const plan = planContactSheets({ durationMs, width: result.width, height: result.height });
    const sheets = await renderSheets(page, plan);
    mkdirSync(join(captureDir(out), "sheets"), { recursive: true });
    result.sheets = sheets.map((b64, i) => {
      const name = `${sheetsBase}_${String(i).padStart(2, "0")}.jpg`;
      writeFileSync(join(captureDir(out), "sheets", name), Buffer.from(b64, "base64"));
      return name;
    });
  }
  await page.close();
  log(JSON.stringify(result));
  return result;
}

async function captureClips() {
  const exercise = parseExerciseId(need("exercise"));
  const models = parseModels(args.models);
  const out = resolve(need("out"));
  const { clips } = JSON.parse(readFileSync(need("clips"), "utf8"));
  mkdirSync(out, { recursive: true });
  const browser = await launch();
  const results = [];
  try {
    for (const clip of clips) {
      const fps = captureFps(clip.file.fps, clip.file.link);
      for (const model of models) {
        const result = await captureOne(browser, {
          exercise,
          path: clip.path,
          clipId: clipIdFor(clip.video_id, model),
          model,
          fps,
          out,
          // sheets once per video, from the first (runtime) model's page
          sheetsBase:
            model === models[0] && !args["no-sheets"] ? clipIdFor(clip.video_id, "lite") : null,
        });
        results.push({ video_id: clip.video_id, ...result });
      }
    }
    const manifest = {
      exercise_id: exercise,
      models,
      environment: await browserInfo(browser),
      // the local path is runner scratch space, not provenance
      clips: clips.map((c) => Object.fromEntries(Object.entries(c).filter(([k]) => k !== "path"))),
      captures: results,
    };
    mkdirSync(captureDir(out), { recursive: true });
    writeFileSync(join(captureDir(out), "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
  } finally {
    await browser.close();
  }
}

/** A local recording (your own, or a consenting person's): same path as CI, no download. */
async function captureFile() {
  const exercise = parseExerciseId(need("exercise"));
  const clipId = need("clip-id");
  if (!/^[a-z0-9_]+$/.test(clipId)) throw new Error(`bad clip id "${clipId}"`);
  const [model] = parseModels(args.model);
  const fps = Number(need("fps"));
  if (!Number.isInteger(fps) || fps < 5 || fps > 60) throw new Error(`bad --fps ${args.fps}`);
  const browser = await launch();
  try {
    await captureOne(browser, {
      exercise,
      path: resolve(need("video")),
      clipId,
      model,
      fps,
      out: resolve(need("out")),
      sheetsBase: args["no-sheets"] ? null : clipId,
    });
  } finally {
    await browser.close();
  }
}

// ---------------------------------------------------------------------------------------------
// mannequin: the synthetic source, as the committed mannequin_* fixtures were made
// ---------------------------------------------------------------------------------------------
async function captureMannequin() {
  const out = resolve(need("out"));
  const clipId = need("clip-id");
  if (!/^[a-z0-9_]+$/.test(clipId)) throw new Error(`bad clip id "${clipId}"`);
  const [model] = parseModels(args.model);
  const browser = await launch();
  try {
    const page = await openTool(browser);
    await field(page, "combobox", "Source").selectOption("mannequin");
    await field(page, "spinbutton", "Loops (one rep each)").fill(String(Number(args.loops)));
    await field(page, "combobox", "Camera").selectOption(args.view === "front" ? "front" : "side");
    await field(page, "textbox", "Hidden loops (comma-separated, 0-based)").fill(args.hidden);
    await field(page, "textbox", "Clip id").fill(clipId);
    await field(page, "combobox", "Model").selectOption(model);
    await field(page, "spinbutton", "fps").fill("30");
    const state = await extract(page, 600_000);
    writeFixture(out, "bodyweight_squat", state.fixture);
    const frames = state.fixture.frames;
    log(
      JSON.stringify({
        clip_id: clipId,
        delegate: state.delegate,
        frames: frames.length,
        person: frames.filter((f) => f.p).length,
        extract_ms: state.extractMs,
        ms_per_frame: Number((state.extractMs / frames.length).toFixed(1)),
        ...(await browserInfo(browser)),
      }),
    );
  } finally {
    await browser.close();
  }
}

// ---------------------------------------------------------------------------------------------
// compare: re-capture vs reference, per clip
// ---------------------------------------------------------------------------------------------
function compare() {
  const refDir = resolve(need("reference"));
  const candDir = resolve(need("candidate"));
  const rows = [];
  for (const name of readdirSync(candDir)
    .filter((f) => f.endsWith(".landmarks.json"))
    .sort()) {
    const ref = join(refDir, name);
    if (!existsSync(ref)) continue;
    const r = compareFixtures(
      JSON.parse(readFileSync(ref, "utf8")),
      JSON.parse(readFileSync(join(candDir, name), "utf8")),
    );
    rows.push({ clip: basename(name, ".landmarks.json"), ...r });
  }
  const f = (n) => n.toFixed(4);
  const md = [
    "| clip | frames ref/new | same timeline | person ref/new | detection mismatch | max abs x,y | mean abs x,y | max abs z | max abs visibility | worst |",
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ...rows.map(
      (r) =>
        `| ${r.clip} | ${r.framesRef}/${r.framesCandidate} | ${r.sameTimeline ? "yes" : "no"} | ${r.personRef}/${r.personCandidate} | ${r.detectionMismatch} | ${f(r.maxAbsXY)} | ${f(r.meanAbsXY)} | ${f(r.maxAbsZ)} | ${f(r.maxAbsVisibility)} | ${r.worst ? `${r.worst.landmark} @ ${r.worst.t_ms} ms` : "-"} |`,
    ),
  ].join("\n");
  console.log(rows.length ? md : "no clip in common with the reference");
  if (args.markdown) writeFileSync(resolve(args.markdown), (rows.length ? md : "") + "\n");
}

// ---------------------------------------------------------------------------------------------
// branch / readme: the fixtures branch the workflow pushes
// ---------------------------------------------------------------------------------------------
function branch() {
  console.log(fixturesBranch(need("exercise"), need("run-id")));
}

function readme() {
  const out = resolve(need("out"));
  const manifest = JSON.parse(readFileSync(join(captureDir(out), "manifest.json"), "utf8"));
  const gate = args.gate === "pass" || args.gate === "fail" ? args.gate : null;
  const text = fixturesReadme(manifest, {
    branch: fixturesBranch(manifest.exercise_id, need("run-id")),
    runUrl: need("run-url"),
    commit: need("commit"),
    gate,
  });
  writeFileSync(join(out, "README.md"), text);
}

const commands = {
  fetch: fetchPexels,
  capture: captureClips,
  file: captureFile,
  mannequin: captureMannequin,
  compare,
  branch,
  readme,
};
if (!commands[command]) {
  console.error(`usage: vision-capture.mjs <${Object.keys(commands).join("|")}> [options]`);
  process.exit(2);
}
try {
  await commands[command]();
} catch (error) {
  console.error(`[vision-capture] ${error instanceof Error ? error.message : String(error)}`);
  process.exit(1);
}
