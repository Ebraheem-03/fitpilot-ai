import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { LandmarkFixture } from "@fitpilot/exercise-contracts";
import { describe, expect, it } from "vitest";
import { buildLandmarkFixture } from "./fixture";
import {
  CAPTURE_EXERCISE_IDS,
  captureFps,
  clipIdFor,
  compareFixtures,
  downloadPexelsVideo,
  fixturesBranch,
  fixturesReadme,
  MAX_DOWNLOAD_REDIRECTS,
  parseExerciseId,
  parseModels,
  parseVideoIds,
  pexelsSourceFor,
  pexelsVideoUrl,
  pickPexelsFile,
  planContactSheets,
  readBodyCapped,
  type PexelsVideo,
} from "./headless";

const CATALOG = join(import.meta.dirname, "../../../../../../data/exercise-catalog");

describe("workflow inputs are validated before they reach a shell, URL or branch name", () => {
  it("accepts only catalogue exercises the capture tool knows", () => {
    const catalogue = readdirSync(CATALOG).map((f) => f.replace(/\.json$/, ""));
    for (const id of CAPTURE_EXERCISE_IDS) expect(catalogue).toContain(id);
    expect(parseExerciseId(" push_up ")).toBe("push_up");
    expect(() => parseExerciseId("plank")).toThrow(/not a capture exercise/);
    expect(() => parseExerciseId("push_up; rm -rf /")).toThrow();
  });

  it("parses comma- or space-separated numeric video ids, deduplicated, in order", () => {
    expect(parseVideoIds("4065452, 5025965 7426039,4065452")).toEqual([
      "4065452",
      "5025965",
      "7426039",
    ]);
  });

  it("rejects anything that isn't a plain numeric id, and empty or oversized lists", () => {
    expect(() => parseVideoIds("")).toThrow(/at least one/);
    expect(() => parseVideoIds("123,abc")).toThrow(/"abc"/);
    expect(() => parseVideoIds("123/../x")).toThrow();
    expect(() => parseVideoIds("$(whoami)")).toThrow();
    expect(() => parseVideoIds("1".repeat(13))).toThrow();
    expect(() => parseVideoIds(Array.from({ length: 31 }, (_, i) => i + 1).join(","))).toThrow(
      /at most 30/,
    );
  });

  it("parses the model list (lite is the runtime model and always comes first)", () => {
    expect(parseModels("lite")).toEqual(["lite"]);
    expect(parseModels("full, lite")).toEqual(["lite", "full"]);
    expect(() => parseModels("heavy")).toThrow(/heavy/);
    expect(() => parseModels("")).toThrow();
  });

  it("names clips as M2 did and branches under fixtures/", () => {
    expect(clipIdFor("4065452", "lite")).toBe("pexels_4065452");
    expect(clipIdFor("4065452", "full")).toBe("pexels_4065452_full");
    expect(fixturesBranch("push_up", "12345678")).toBe("fixtures/push_up-12345678");
    expect(() => fixturesBranch("push_up", "12a")).toThrow();
  });
});

const file = (
  width: number,
  height: number,
  extra: Partial<PexelsVideo["video_files"][0]> = {},
) => ({
  quality: "sd",
  file_type: "video/mp4",
  width,
  height,
  fps: 29.97,
  link: `https://videos.pexels.com/video-files/1/1-sd_${width}_${height}_30fps.mp4`,
  ...extra,
});

describe("pickPexelsFile", () => {
  const video: PexelsVideo = {
    id: 1,
    video_files: [
      file(1920, 1080, { quality: "hd" }),
      file(426, 240),
      file(640, 360),
      file(960, 540),
    ],
  };

  it("takes the smallest mp4 whose short side is at least 360 px (the M2 rule)", () => {
    expect(pickPexelsFile(video)).toEqual({
      link: "https://videos.pexels.com/video-files/1/1-sd_640_360_30fps.mp4",
      width: 640,
      height: 360,
      fps: 30,
    });
  });

  it("prefers the exact rendition of an existing fixture, so a re-capture is like for like", () => {
    expect(pickPexelsFile(video, { width: 426, height: 240 }).width).toBe(426);
    // no such rendition: fall back to the rule
    expect(pickPexelsFile(video, { width: 506, height: 960 }).width).toBe(640);
  });

  it("works for portrait video", () => {
    const portrait = { id: 2, video_files: [file(240, 426), file(360, 640), file(720, 1280)] };
    expect(pickPexelsFile(portrait)).toMatchObject({ width: 360, height: 640 });
  });

  it("never downloads from anywhere but Pexels' video host over https", () => {
    const elsewhere = {
      id: 3,
      video_files: [
        file(640, 360, { link: "https://evil.example/v.mp4" }),
        file(640, 360, { link: "http://videos.pexels.com/v.mp4" }),
        file(640, 360, { link: "https://videos.pexels.com.evil.example/v.mp4" }),
      ],
    };
    expect(() => pickPexelsFile(elsewhere)).toThrow(/no usable mp4/);
  });

  it("ignores non-mp4 files and files without dimensions, and fails loudly when none is left", () => {
    const none = {
      id: 4,
      video_files: [
        file(640, 360, { file_type: "video/webm" }),
        file(0, 0, { width: null, height: null }),
        file(426, 240),
      ],
    };
    expect(() => pickPexelsFile(none)).toThrow(/video 4.*short side ≥ 360/);
  });
});

describe("captureFps", () => {
  it("uses the native frame rate, rounded (fixtures stay at the clip's own rate, as in M2)", () => {
    expect(captureFps(29.97, "x.mp4")).toBe(30);
    expect(captureFps(23.976, "x.mp4")).toBe(24);
    expect(captureFps(25, "x.mp4")).toBe(25);
  });

  it("caps high frame rates at 30 (the runtime processes at most 30 fps)", () => {
    expect(captureFps(59.94, "x.mp4")).toBe(30);
  });

  it("falls back to the rate in the file name, and refuses to guess beyond that", () => {
    expect(captureFps(null, "https://videos.pexels.com/video-files/1/1-sd_640_360_25fps.mp4")).toBe(
      25,
    );
    expect(() => captureFps(undefined, "https://videos.pexels.com/v.mp4")).toThrow(/frame rate/);
  });
});

describe("planContactSheets", () => {
  it("samples one frame per 150 ms on the fixture's own clock, 8 × 6 per sheet", () => {
    const plan = planContactSheets({ durationMs: 10_000, width: 640, height: 360 });
    const times = plan.pages.flatMap((p) => p.frames.map((f) => f.tMs));
    expect(times.slice(0, 4)).toEqual([0, 150, 300, 450]);
    expect(times.at(-1)).toBe(9900);
    expect(times).toHaveLength(67);
    expect(plan.pages.map((p) => p.frames.length)).toEqual([48, 19]);
    expect(plan.pages[1]!.frames[0]).toEqual({ tMs: 7200, col: 0, row: 0 });
    expect(plan.pages[0]!.frames[9]).toEqual({ tMs: 1350, col: 1, row: 1 });
  });

  it("keeps thumbnails small: the long side is 240 px, aspect kept, even sizes", () => {
    expect(planContactSheets({ durationMs: 1000, width: 640, height: 360 })).toMatchObject({
      thumbWidth: 240,
      thumbHeight: 136,
    });
    expect(planContactSheets({ durationMs: 1000, width: 360, height: 640 })).toMatchObject({
      thumbWidth: 136,
      thumbHeight: 240,
    });
  });

  it("rejects a clip without a length", () => {
    expect(() => planContactSheets({ durationMs: 0, width: 640, height: 360 })).toThrow();
  });
});

describe("fixturesReadme", () => {
  const manifest = {
    exercise_id: "push_up",
    models: ["lite", "full"] as ("lite" | "full")[],
    environment: { chromium: "158.0", platform: "linux", arch: "x64", cpus: 4 },
    clips: [
      {
        video_id: "123",
        page_url: "https://www.pexels.com/video/push-ups-123/",
        creator: "A | B\nC",
        file: { width: 640, height: 360, fps: 30 },
      },
    ],
    captures: [
      {
        video_id: "123",
        clip_id: "pexels_123",
        model: "lite" as const,
        delegate: "CPU",
        frames: 300,
        person_ratio: 0.97,
        ms_per_frame: 41.2,
        sheets: ["pexels_123_00.jpg"],
      },
      {
        video_id: "123",
        clip_id: "pexels_123_full",
        model: "full" as const,
        delegate: "CPU",
        frames: 300,
        person_ratio: 0.98,
        ms_per_frame: 60.1,
      },
    ],
  };
  const readme = fixturesReadme(manifest, {
    branch: "fixtures/push_up-42",
    runUrl: "https://github.com/o/r/actions/runs/42",
    commit: "abc1234",
    gate: null,
  });

  it("says what the branch is for and that it is never merged", () => {
    expect(readme).toContain("fixtures/push_up-42");
    expect(readme).toMatch(/never merge/i);
    expect(readme).toContain("https://github.com/o/r/actions/runs/42");
  });

  it("credits every video, with table-safe creator names", () => {
    expect(readme).toContain("[123](https://www.pexels.com/video/push-ups-123/)");
    expect(readme).toContain("A / B C");
  });

  it("gives the exact command to take each landmark file into a PR", () => {
    expect(readme).toContain(
      "git checkout origin/fixtures/push_up-42 -- data/evaluation-fixtures/vision/push_up/pexels_123.landmarks.json",
    );
    expect(readme).toContain(
      "data/evaluation-fixtures/vision/push_up/pexels_123_full.landmarks.json",
    );
    expect(readme).toContain("capture/sheets/pexels_123_00.jpg");
  });

  it("reports the re-capture gate only when there was one", () => {
    expect(readme).not.toContain("Re-capture check");
    const withGate = fixturesReadme(
      { ...manifest, exercise_id: "bodyweight_squat" },
      { branch: "fixtures/bodyweight_squat-42", runUrl: "u", commit: "c", gate: "pass" },
    );
    expect(withGate).toContain("Re-capture check");
    expect(withGate).toContain("capture/comparison.md");
    expect(withGate).toMatch(/test:vision.*pass/);
  });

  it("says contact sheets are not on the branch when the run rendered none (ADR-0012, 2026-12-15)", () => {
    expect(readme).not.toMatch(/sheets are not on this branch/);
    const noSheets = fixturesReadme(
      { ...manifest, captures: manifest.captures.map((c) => ({ ...c, sheets: undefined })) },
      { branch: "fixtures/push_up-42", runUrl: "u", commit: "c", gate: null },
    );
    expect(noSheets).not.toContain("capture/sheets/");
    expect(noSheets).not.toMatch(/downscaled contact sheets are here/);
    expect(noSheets).toMatch(/sheets are not on this branch/);
  });
});

describe("pexelsVideoUrl: every download hop stays on Pexels' video host", () => {
  it("accepts https links on videos.pexels.com and resolves a relative Location", () => {
    expect(pexelsVideoUrl("https://videos.pexels.com/video-files/1/1-sd_640_360_30fps.mp4")).toBe(
      "https://videos.pexels.com/video-files/1/1-sd_640_360_30fps.mp4",
    );
    expect(
      pexelsVideoUrl("/video-files/1/b.mp4", "https://videos.pexels.com/video-files/1/a.mp4"),
    ).toBe("https://videos.pexels.com/video-files/1/b.mp4");
  });

  it("refuses other hosts, plain http, look-alike hosts, credentials, ports and missing links", () => {
    const base = "https://videos.pexels.com/video-files/1/a.mp4";
    for (const bad of [
      "https://evil.example/v.mp4",
      "http://videos.pexels.com/v.mp4",
      "https://videos.pexels.com.evil.example/v.mp4",
      "https://videos.pexels.com@evil.example/v.mp4",
      "https://user:pw@videos.pexels.com/v.mp4",
      "https://videos.pexels.com:8443/v.mp4",
      "//evil.example/v.mp4",
      "",
      null,
    ]) {
      expect(() => pexelsVideoUrl(bad, base), String(bad)).toThrow(/videos\.pexels\.com/);
    }
    // a relative link needs a base to resolve against
    expect(() => pexelsVideoUrl("/video-files/1/b.mp4")).toThrow(/videos\.pexels\.com/);
  });
});

describe("readBodyCapped", () => {
  /** A pull stream of `chunks` chunks of `size` bytes that counts how many were pulled. */
  const counted = (chunks: number, size: number) => {
    const state = { pulled: 0, cancelled: false };
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (state.pulled === chunks) return controller.close();
        state.pulled++;
        controller.enqueue(new Uint8Array(size).fill(state.pulled));
      },
      cancel() {
        state.cancelled = true;
      },
    });
    return { body, state };
  };

  it("returns the whole body when it fits", async () => {
    const { body } = counted(3, 4);
    const bytes = await readBodyCapped(body, 12, "12");
    expect(Array.from(bytes)).toEqual([1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3]);
  });

  it("aborts as soon as the cap is passed, without reading the rest", async () => {
    const { body, state } = counted(1000, 1024);
    await expect(readBodyCapped(body, 4096, null)).rejects.toThrow(/more than 4096 bytes/);
    expect(state.pulled).toBeLessThan(10);
    expect(state.cancelled).toBe(true);
  });

  it("refuses a declared length over the cap before reading anything", async () => {
    const { body, state } = counted(10, 10);
    await expect(readBodyCapped(body, 50, "100")).rejects.toThrow(/100 bytes/);
    expect(state.pulled).toBe(0);
    expect(state.cancelled).toBe(true);
  });

  it("refuses a response without a body", async () => {
    await expect(readBodyCapped(null, 50, null)).rejects.toThrow(/no body/);
  });
});

describe("downloadPexelsVideo", () => {
  const A = "https://videos.pexels.com/video-files/1/a.mp4";
  /** A fake fetch answering from a table and recording every request. */
  const fakeFetch = (routes: Record<string, () => Response>) => {
    const calls: { url: string; redirect: RequestRedirect | undefined }[] = [];
    const fn = async (url: string | URL | Request, init?: RequestInit) => {
      calls.push({ url: String(url), redirect: init?.redirect });
      const route = routes[String(url)];
      if (!route) throw new Error(`unexpected request to ${String(url)}`);
      return route();
    };
    return { fn: fn as typeof fetch, calls };
  };
  const redirect = (to: string) => () =>
    new Response(null, { status: 302, headers: { location: to } });
  const ok = (bytes: number) => () => new Response(new Uint8Array(bytes).fill(7));

  it("downloads a direct link with redirects handled by hand", async () => {
    const f = fakeFetch({ [A]: ok(10) });
    const got = await downloadPexelsVideo(A, { fetch: f.fn, maxBytes: 100 });
    expect(got).toMatchObject({ url: A, redirects: 0 });
    expect(got.bytes.length).toBe(10);
    expect(f.calls).toEqual([{ url: A, redirect: "manual" }]);
  });

  it("follows a redirect that stays on videos.pexels.com", async () => {
    const B = "https://videos.pexels.com/video-files/1/b.mp4";
    const f = fakeFetch({ [A]: redirect("/video-files/1/b.mp4"), [B]: ok(5) });
    const got = await downloadPexelsVideo(A, { fetch: f.fn, maxBytes: 100 });
    expect(got).toMatchObject({ url: B, redirects: 1 });
    expect(f.calls.map((c) => c.redirect)).toEqual(["manual", "manual"]);
  });

  it("refuses a redirect off the host without requesting it", async () => {
    const f = fakeFetch({ [A]: redirect("https://evil.example/v.mp4") });
    await expect(downloadPexelsVideo(A, { fetch: f.fn, maxBytes: 100 })).rejects.toThrow(
      /videos\.pexels\.com/,
    );
    expect(f.calls).toHaveLength(1);
  });

  it("refuses a starting link off the host without any request", async () => {
    const f = fakeFetch({});
    await expect(
      downloadPexelsVideo("https://evil.example/v.mp4", { fetch: f.fn, maxBytes: 100 }),
    ).rejects.toThrow(/videos\.pexels\.com/);
    expect(f.calls).toHaveLength(0);
  });

  it("gives up after a few redirects", async () => {
    const B = "https://videos.pexels.com/b.mp4";
    const f = fakeFetch({ [A]: redirect(B), [B]: redirect(A) });
    await expect(downloadPexelsVideo(A, { fetch: f.fn, maxBytes: 100 })).rejects.toThrow(
      /redirects/,
    );
    expect(f.calls).toHaveLength(MAX_DOWNLOAD_REDIRECTS + 1);
  });

  it("fails on an HTTP error and on a body over the cap", async () => {
    const err = fakeFetch({ [A]: () => new Response("no", { status: 404 }) });
    await expect(downloadPexelsVideo(A, { fetch: err.fn, maxBytes: 100 })).rejects.toThrow(/404/);
    const big = fakeFetch({ [A]: ok(101) });
    await expect(downloadPexelsVideo(A, { fetch: big.fn, maxBytes: 100 })).rejects.toThrow(
      /more than 100 bytes|101 bytes/,
    );
  });
});

describe("compareFixtures", () => {
  const raw = (dx: number) => {
    const a = new Float32Array(33 * 4);
    for (let i = 0; i < 33; i++) a.set([0.5 + dx, 0.4, -0.1, 0.9], i * 4);
    return a;
  };
  const fixture = (frames: (Float32Array | null)[]) =>
    LandmarkFixture.parse(
      buildLandmarkFixture({
        clipId: "c",
        exerciseId: "bodyweight_squat",
        kind: "synthetic",
        model: "lite",
        width: 640,
        height: 480,
        fps: 30,
        frames: frames.map((landmarks, i) => ({ tMs: (i * 1000) / 30, landmarks })),
      }),
    );

  it("reports identical captures as identical", () => {
    const a = fixture([raw(0), null, raw(0)]);
    expect(compareFixtures(a, a)).toMatchObject({
      sameTimeline: true,
      framesCompared: 3,
      bothDetected: 2,
      detectionMismatch: 0,
      maxAbsXY: 0,
      meanAbsXY: 0,
    });
  });

  it("measures the largest landmark shift and counts frames where only one saw a person", () => {
    const report = compareFixtures(
      fixture([raw(0), raw(0), null, raw(0)]),
      fixture([raw(0.002), null, raw(0), raw(-0.01)]),
    );
    expect(report.detectionMismatch).toBe(2);
    expect(report.bothDetected).toBe(2);
    expect(report.maxAbsXY).toBeCloseTo(0.01, 6);
    expect(report.worst).toMatchObject({ t_ms: 100 });
    expect(report.personRef).toBe(3);
    expect(report.personCandidate).toBe(3);
  });

  it("compares only shared timestamps and says when the timelines differ", () => {
    const report = compareFixtures(fixture([raw(0), raw(0), raw(0)]), fixture([raw(0), raw(0)]));
    expect(report).toMatchObject({ sameTimeline: false, framesCompared: 2 });
  });

  it("refuses to compare fixtures with different landmark layouts", () => {
    const a = fixture([raw(0)]);
    const b = { ...a, landmark_names: a.landmark_names.slice(1) };
    expect(() => compareFixtures(a, b)).toThrow(/landmark/);
  });
});

describe("pexelsSourceFor", () => {
  const sources = (videos: unknown[]) => JSON.stringify({ videos });
  const entry = (extra: Record<string, unknown> = {}) => ({
    id: 4367576,
    exercise_id: "push_up",
    url: "https://www.pexels.com/video/a-man-doing-push-ups-4367576/",
    duration: 31,
    user: { name: "Pavel Danilyuk" },
    video_files: [
      {
        quality: "sd",
        file_type: "video/mp4",
        width: 640,
        height: 360,
        fps: 29.97,
        link: "https://videos.pexels.com/video-files/4367576/4367576-sd_640_360_30fps.mp4",
      },
    ],
    ...extra,
  });

  it("returns the recorded video for an id of the right exercise", () => {
    const video = pexelsSourceFor(sources([entry()]), "push_up", "4367576");
    expect(video.id).toBe(4367576);
    expect(pickPexelsFile(video).width).toBe(640);
  });

  it("refuses an id that is not recorded", () => {
    expect(() => pexelsSourceFor(sources([entry()]), "push_up", "1")).toThrow(/not in/);
  });

  it("refuses a video recorded for another exercise", () => {
    expect(() => pexelsSourceFor(sources([entry()]), "bodyweight_squat", "4367576")).toThrow(
      /push_up/,
    );
  });

  it("refuses a file link off the Pexels video host", () => {
    const bad = entry({
      video_files: [{ ...entry().video_files[0], link: "https://example.com/x.mp4" }],
    });
    expect(() => pickPexelsFile(pexelsSourceFor(sources([bad]), "push_up", "4367576"))).toThrow(
      /usable/,
    );
  });

  it("refuses a malformed file", () => {
    expect(() => pexelsSourceFor("{}", "push_up", "4367576")).toThrow(/videos/);
    expect(() => pexelsSourceFor(sources([{ id: "x" }]), "push_up", "1")).toThrow();
  });

  it("covers every clip id in the committed sources file", () => {
    const raw = readFileSync(
      join(import.meta.dirname, "../../../../../../data/evaluation-fixtures/pexels-sources.json"),
      "utf8",
    );
    const { videos } = JSON.parse(raw) as { videos: { id: number; exercise_id: string }[] };
    expect(videos.length).toBeGreaterThan(0);
    for (const v of videos) {
      const video = pexelsSourceFor(raw, v.exercise_id, String(v.id));
      expect(() => pickPexelsFile(video)).not.toThrow();
    }
  });
});
