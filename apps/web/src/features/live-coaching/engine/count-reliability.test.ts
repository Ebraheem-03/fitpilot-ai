import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { LandmarkFixture } from "@fitpilot/exercise-contracts";
import { decodeFrames, PushUpAnalyzer, SquatAnalyzer } from "@fitpilot/exercise-rules";
import { describe, expect, it } from "vitest";
import type { Analyzer } from "./engine";

const VISION = join(__dirname, "../../../../../../data/evaluation-fixtures/vision");

/**
 * Principle 3 at frame level, on every recorded clip: an analyzer counts a rep only on a frame
 * where it calls tracking reliable, and its count never moves on an unreliable frame. This is
 * what the live e2e relies on when it cannot compare the DOM's (settled, 300 ms late) status
 * with the frame that completed a rep.
 */
describe.each([
  ["bodyweight_squat", () => new SquatAnalyzer() as Analyzer],
  ["push_up", () => new PushUpAnalyzer() as Analyzer],
])("%s: reps are counted only on reliable frames", (exercise, create) => {
  const dir = join(VISION, exercise);
  const clips = readdirSync(dir).filter((f) => f.endsWith(".landmarks.json"));

  it("holds on every recorded clip", () => {
    expect(clips.length).toBeGreaterThan(5);
    let counted = 0;
    for (const file of clips) {
      const fixture = LandmarkFixture.parse(JSON.parse(readFileSync(join(dir, file), "utf8")));
      const analyzer = create();
      let reps = 0;
      for (const { tMs, frame } of decodeFrames(fixture)) {
        const r = analyzer.step(frame, tMs);
        if (r.repCompleted) {
          counted += 1;
          expect(r.tracking.reliable, `${file} @ ${tMs} ms counted a rep while unreliable`).toBe(
            true,
          );
        }
        if (r.reps !== reps) {
          expect(r.tracking.reliable, `${file} @ ${tMs} ms moved the count unreliably`).toBe(true);
          reps = r.reps;
        }
      }
    }
    expect(counted).toBeGreaterThan(20); // not vacuous
  });
});
