import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ExerciseContract, type PlannedExercise } from "@fitpilot/exercise-contracts";
import { describe, expect, it } from "vitest";
import { resolveRunnerExercises } from "./runner-exercises";

const planned = (exercise_id: string): PlannedExercise =>
  ({ exercise_id, sets: 3, reps: 10, duration_s: null, rest_s: 60 }) as PlannedExercise;
const squat = {
  id: "bodyweight_squat",
  name: "Bodyweight squat",
  prescription: "reps",
  instructions: ["Stand tall."],
  required_landmarks: [],
  animation: null,
  supported_capabilities: ["rep_counting"],
} as unknown as ExerciseContract;

describe("resolveRunnerExercises", () => {
  it("uses the catalogue's name, prescription and instructions", () => {
    const { exercises, missing } = resolveRunnerExercises([planned("bodyweight_squat")], [squat]);
    expect(missing).toEqual([]);
    expect(exercises[0]).toMatchObject({ id: "bodyweight_squat", name: "Bodyweight squat" });
  });

  it("reports an exercise the catalogue no longer has, and never invents an entry for it", () => {
    const { exercises, missing } = resolveRunnerExercises(
      [planned("bodyweight_squat"), planned("retired_move")],
      [squat],
    );
    expect(missing).toEqual(["retired_move"]);
    expect(exercises.map((e) => e.id)).toEqual(["bodyweight_squat"]);
  });
});

describe("resolveRunnerExercises with the real catalogue (M4 S4)", () => {
  const load = (id: string) =>
    ExerciseContract.parse(
      JSON.parse(
        readFileSync(join(__dirname, `../../../../../data/exercise-catalog/${id}.json`), "utf8"),
      ),
    );
  const catalogue = ["bodyweight_squat", "push_up", "dumbbell_biceps_curl", "plank"].map(load);

  it("tracks exactly the exercises that have an analyzer, picked by exercise_id", () => {
    const { exercises } = resolveRunnerExercises(
      catalogue.map((e) => planned(e.id)),
      catalogue,
    );
    expect(Object.fromEntries(exercises.map((e) => [e.id, e.tracked]))).toEqual({
      bodyweight_squat: true,
      push_up: true,
      dumbbell_biceps_curl: false, // curl tracking is deferred to M5 (owner decision 2026-12-14, ADR-0015)
      plank: false,
    });
  });

  it("carries the catalogue's camera views to the live page, not a hard-coded view", () => {
    const { exercises } = resolveRunnerExercises([planned("push_up")], catalogue);
    expect(exercises[0]!.camera_views).toEqual(["side"]);
  });
});
