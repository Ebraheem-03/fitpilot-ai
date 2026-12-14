import { PushUpAnalyzer, SquatAnalyzer } from "@fitpilot/exercise-rules";
import { describe, expect, it } from "vitest";
import { analyzerFor } from "./analyzers";

describe("analyzerFor (FR-04: the analyzer follows the exercise)", () => {
  it("maps the squat to the squat analyzer and the push-up to the push-up analyzer", () => {
    expect(analyzerFor("bodyweight_squat")?.()).toBeInstanceOf(SquatAnalyzer);
    expect(analyzerFor("push_up")?.()).toBeInstanceOf(PushUpAnalyzer);
  });

  it("builds a fresh analyzer each time, so one set never inherits another's state", () => {
    const create = analyzerFor("push_up")!;
    expect(create()).not.toBe(create());
  });

  it("has no analyzer for exercises without one: they stay manual-only", () => {
    // curl tracking is deferred to M5 by owner decision (2026-12-15, see ADR-0015 status); in M4 the curl stays a 3D demo with manual sets; the rest have no vision spec
    for (const id of ["dumbbell_biceps_curl", "plank", "glute_bridge", "nonsense", ""]) {
      expect(analyzerFor(id), id).toBeUndefined();
    }
  });

  it("does not resolve inherited object keys as exercises", () => {
    expect(analyzerFor("constructor")).toBeUndefined();
    expect(analyzerFor("toString")).toBeUndefined();
  });
});
