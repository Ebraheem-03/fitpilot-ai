// FR-05, M4 S0 (ADR-0012): fixture capture runs headless. The CI capture workflow
// (.github/workflows/vision-capture.yml) is dispatch-only, so this spec keeps its capture path
// honest on every PR: /dev/capture, driven the way scripts/vision-capture.mjs drives it, re-creates
// the committed mannequin fixture closely enough that the squat analyzer counts exactly as it does
// on the committed one.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ClipLabels, LandmarkFixture } from "@fitpilot/exercise-contracts";
import { evaluateClip, SquatAnalyzer } from "@fitpilot/exercise-rules";
import { expect, test } from "@playwright/test";
import { compareFixtures } from "../../src/features/live-coaching/capture/headless";

const DIR = join(__dirname, "../../../../data/evaluation-fixtures/vision/bodyweight_squat");
const load = <T>(schema: { parse(v: unknown): T }, name: string) =>
  schema.parse(JSON.parse(readFileSync(join(DIR, name), "utf8")));

test("headless /dev/capture reproduces the committed mannequin fixture and its rep counts", async ({
  page,
}) => {
  test.setTimeout(300_000);
  const committed = load(LandmarkFixture, "mannequin_side_lite.landmarks.json");
  const labels = load(ClipLabels, "mannequin_side_lite.labels.json");

  await page.goto("/dev/capture");
  const field = (role: "combobox" | "textbox" | "spinbutton", name: string) =>
    page.getByRole(role, { name, exact: true });
  await field("combobox", "Source").selectOption("mannequin");
  await field("spinbutton", "Loops (one rep each)").fill("6");
  await field("combobox", "Camera").selectOption("side");
  await field("textbox", "Hidden loops (comma-separated, 0-based)").fill("3");
  await field("textbox", "Clip id").fill("mannequin_side_lite");
  await field("combobox", "Model").selectOption("lite");
  await field("spinbutton", "fps").fill("30");
  await page.getByRole("button", { name: "Extract landmarks" }).click();
  await expect(page.getByTestId("capture-status")).toHaveAttribute("data-status", "done", {
    timeout: 240_000,
  });
  const state = await page.evaluate(() => window.__capture!);
  const fresh = LandmarkFixture.parse(state.fixture);

  // headless Chromium has no hardware WebGL2, so `auto` runs the CPU delegate (ADR-0010)
  expect(state.delegate).toBe("CPU");
  expect({ ...fresh, frames: [] }).toEqual({ ...committed, frames: [] });

  const diff = compareFixtures(committed, fresh);
  expect(diff.sameTimeline).toBe(true);
  // 600 of 720 frames show the mannequin (loop 3 is an empty room) in both captures
  expect([diff.personRef, diff.personCandidate]).toEqual([600, 600]);
  expect(diff.detectionMismatch).toBeLessThanOrEqual(7); // ≤ 1 % of frames
  // Linux x64 vs the committed macOS capture, 2026-12-12: max 0.026, mean 0.001 (normalised
  // image units). The bounds are a tripwire for a broken capture path, not a calibration.
  expect(diff.maxAbsXY).toBeLessThan(0.1);
  expect(diff.meanAbsXY).toBeLessThan(0.005);

  const before = evaluateClip(new SquatAnalyzer(), committed, labels, 400);
  const after = evaluateClip(new SquatAnalyzer(), fresh, labels, 400);
  expect(after).toMatchObject({
    counted: before.counted,
    truePositives: before.truePositives,
    falsePositives: 0,
    repsInUntrackable: 0,
  });
  expect(after.cuesEmitted).toHaveLength(before.cuesEmitted.length);
});
