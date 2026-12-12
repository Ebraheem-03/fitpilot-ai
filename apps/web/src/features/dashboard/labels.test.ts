import { describe, expect, it } from "vitest";
import * as labels from "./labels";

/**
 * FR-10: progress copy describes recorded activity only. It never claims strength, fitness or
 * body changes, and never medical effects: a few sessions cannot show that.
 */
const CLAIMS =
  /\b(stronger|strength|fitter|fitness|muscles?|fat|weight|leaner|gains?|gained|improv\w*|better shape|results?|transform\w*|burn\w*|tone[ds]?|get(?:ting)? fit|healthier|cures?|treat\w*|rehab\w*)\b/i;

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(strings);
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

describe("progress copy", () => {
  const exported = Object.entries(labels)
    .filter(([, value]) => typeof value !== "function")
    .flatMap(([name, value]) => strings(value).map((text) => ({ name, text })));

  it("covers a useful amount of copy", () => {
    expect(exported.length).toBeGreaterThan(15);
  });

  it.each(exported)("$name makes no claim about the body", ({ text }) => {
    expect(text).not.toMatch(CLAIMS);
  });

  it("generated labels state recorded numbers and nothing else", () => {
    const point = { skipped: false, set_count: 3, total_reps: 30, total_duration_s: 0 };
    const generated = [
      labels.pointLabel(point),
      labels.pointLabel({ ...point, total_reps: 0, total_duration_s: 90 }),
      labels.pointLabel({ ...point, skipped: true }),
      labels.citedLabel({
        session_id: "s",
        completed_at: "2026-12-01T10:00:00+00:00",
        sets_recorded: 3,
        total_reps: 30,
        total_duration_s: 0,
        perceived_difficulty: 9,
      }),
      labels.reportedLabel(7),
      labels.reportedLabel(null),
      labels.weekLabel("2026-12-07"),
      labels.formatDay("2026-12-01T10:00:00+00:00"),
    ];
    for (const text of generated) expect(text).not.toMatch(CLAIMS);
    expect(generated.slice(0, 3)).toEqual(["3 sets · 30 reps", "3 sets · 90 s", "Skipped"]);
    expect(generated[3]).toBe("3 sets recorded, 30 reps, you rated it 9/10");
    expect(generated[6]).toBe("Week of 7 Dec");
    expect(generated[7]).toBe("1 Dec 2026");
  });

  it("says in words that the numbers describe recorded activity only", () => {
    expect(labels.RECORDED_ONLY_NOTE).toMatch(/only describe what you recorded/);
    expect(labels.ADJUSTMENTS_INTRO).toMatch(/only suggest/);
    expect(labels.PENDING_NOTE).toMatch(/does not change until you accept/);
  });

  it("gives every refusal the API can send a message", () => {
    for (const code of Object.keys(labels.PROPOSE_ERRORS)) {
      expect(labels.PROPOSE_ERRORS[code as keyof typeof labels.PROPOSE_ERRORS]).toBeTruthy();
    }
  });
});
