// @vitest-environment jsdom
import type { AdjustmentSuggestions, ProgressSummary } from "@fitpilot/exercise-contracts";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./actions", () => ({ proposeAdjustmentsAction: vi.fn() }));
const { ProgressView } = await import("./ProgressView");
const { Adjustments } = await import("./Adjustments");

afterEach(cleanup);

const S1 = "11111111-1111-4111-8111-111111111111";
const S2 = "22222222-2222-4222-8222-222222222222";
const PLAN = "33333333-3333-4333-8333-333333333333";
const names = new Map([
  ["bodyweight_squat", "Bodyweight Squat"],
  ["plank", "Plank"],
]);
const squat = (reps: number) => ({
  exercise_id: "bodyweight_squat",
  sets: 3,
  reps,
  duration_s: null,
  rest_s: 60,
  progression: "Add a rep.",
});
const point = (session_id: string, day: string, overrides = {}) => ({
  session_id,
  completed_at: `2026-12-${day}T10:00:00+00:00`,
  skipped: false,
  tracked: false,
  set_count: 3,
  total_reps: 30,
  total_duration_s: 0,
  cue_count: 0,
  perceived_difficulty: null,
  ...overrides,
});

const progress = (overrides: Partial<ProgressSummary> = {}): ProgressSummary => ({
  weeks: 8,
  since: "2026-10-19T00:00:00+00:00",
  until: "2026-12-12T10:00:00+00:00",
  consistency: {
    sessions_completed: 2,
    active_days: 2,
    target_days_per_week: 3,
    weeks_at_target: 0,
    weeks_detail: [
      { week_start: "2026-11-30", sessions_completed: 0 },
      { week_start: "2026-12-07", sessions_completed: 2 },
    ],
  },
  completion: {
    sessions_started: 3,
    sessions_completed: 2,
    exercises_recorded: 3,
    exercises_skipped: 1,
  },
  exercises: [
    {
      exercise_id: "bodyweight_squat",
      sessions_done: 2,
      sessions_skipped: 0,
      total_sets: 6,
      total_reps: 60,
      total_duration_s: 0,
      cue_count: 2,
      cue_counts: { "squat.depth.shallow": 2 },
      points: [point(S1, "01"), point(S2, "03", { perceived_difficulty: 7 })],
    },
    {
      exercise_id: "plank",
      sessions_done: 1,
      sessions_skipped: 1,
      total_sets: 3,
      total_reps: 0,
      total_duration_s: 90,
      cue_count: 0,
      cue_counts: {},
      points: [
        point(S1, "01", { total_reps: 0, total_duration_s: 90 }),
        point(S2, "03", { skipped: true, set_count: 0, total_reps: 0 }),
      ],
    },
  ],
  ...overrides,
});

describe("ProgressView", () => {
  it("for a trainer: the same numbers without links into the member's own pages", () => {
    render(<ProgressView progress={progress()} names={names} viewer="trainer" />);
    expect(screen.getByTestId("stat-completed").textContent).toBe("2");
    expect(screen.queryByRole("navigation", { name: "Time period" })).toBeNull();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(screen.getByText("Days trained")).toBeTruthy();
  });

  it("shows consistency, completion and per-exercise totals from the recorded numbers", () => {
    render(<ProgressView progress={progress()} names={names} />);
    expect(screen.getByTestId("stat-completed").textContent).toBe("2");
    expect(screen.getByTestId("stat-active-days").textContent).toBe("2");
    expect(screen.getByTestId("stat-started").textContent).toBe("3");
    expect(screen.getByTestId("stat-weeks-at-target").textContent).toBe("0 of 8");
    const rows = screen.getAllByTestId("week-row");
    expect(rows.map((r) => within(r).getByTestId("week-count").textContent)).toEqual([
      "0 workouts",
      "2 workouts",
    ]);
    expect(screen.getByTestId("completion-line").textContent).toBe(
      "3 exercise entries recorded, 1 skipped.",
    );

    const [squatCard, plankCard] = screen.getAllByTestId("exercise-progress");
    expect(within(squatCard!).getByText("Bodyweight Squat")).toBeTruthy();
    expect(within(squatCard!).getByTestId("exercise-totals").textContent).toBe(
      "Recorded in 2 workouts · 6 sets · 60 reps in total",
    );
    expect(within(squatCard!).getByTestId("exercise-cues").textContent).toContain(
      "squat depth shallow × 2",
    );
    // newest first, each linking to that workout's summary
    const lines = within(squatCard!).getByTestId("exercise-points").querySelectorAll("li");
    expect(lines[0]!.textContent).toContain("3 Dec 2026");
    expect(lines[0]!.textContent).toContain("3 sets · 30 reps · rated 7/10");
    expect(lines[1]!.textContent).toContain("not rated");
    expect(
      within(lines[0] as HTMLElement)
        .getByRole("link")
        .getAttribute("href"),
    ).toBe(`/app/workouts/${S2}/summary`);
    expect(within(plankCard!).getByTestId("exercise-totals").textContent).toContain("skipped in 1");
    expect(within(plankCard!).getByTestId("exercise-points").textContent).toContain("Skipped");
  });

  it("says plainly when nothing was recorded, and never invents a number", () => {
    render(
      <ProgressView
        progress={progress({
          exercises: [],
          consistency: {
            sessions_completed: 0,
            active_days: 0,
            target_days_per_week: null,
            weeks_at_target: null,
            weeks_detail: [{ week_start: "2026-12-07", sessions_completed: 0 }],
          },
          completion: {
            sessions_started: 0,
            sessions_completed: 0,
            exercises_recorded: 0,
            exercises_skipped: 0,
          },
        })}
        names={names}
      />,
    );
    expect(screen.getByTestId("no-sessions").textContent).toContain("haven't recorded a workout");
    expect(screen.getByTestId("no-exercises")).toBeTruthy();
    expect(screen.queryByTestId("stat-completed")).toBeNull();
  });

  it("offers the other time periods as links and marks the current one", () => {
    render(<ProgressView progress={progress()} names={names} />);
    const nav = screen.getByRole("navigation", { name: "Time period" });
    expect(within(nav).getByText("8 weeks").getAttribute("aria-current")).toBe("page");
    expect(within(nav).getByRole("link", { name: "12 weeks" }).getAttribute("href")).toBe(
      "/app/progress?weeks=12",
    );
  });

  it("always says the numbers only describe what was recorded", () => {
    render(<ProgressView progress={progress()} names={names} />);
    expect(screen.getByTestId("recorded-only-note").textContent).toMatch(
      /only describe what you recorded/,
    );
  });
});

const citation = {
  rule_id: "progress.two_full_sessions" as const,
  exercise_id: "bodyweight_squat",
  day_of_week: "monday" as const,
  sessions: [
    {
      session_id: S2,
      completed_at: "2026-12-03T10:00:00+00:00",
      sets_recorded: 3,
      total_reps: 30,
      total_duration_s: 0,
      perceived_difficulty: null,
    },
    {
      session_id: S1,
      completed_at: "2026-12-01T10:00:00+00:00",
      sets_recorded: 3,
      total_reps: 30,
      total_duration_s: 0,
      perceived_difficulty: 6,
    },
  ],
};
const suggestion = {
  ...citation,
  before: squat(10),
  after: squat(11),
  summary:
    "You recorded all 3 planned sets of 10 reps for Bodyweight Squat in your last two Monday workouts. Proposed: 11 reps per set.",
};
const none: AdjustmentSuggestions = {
  plan_id: PLAN,
  suggestions: [],
  pending: null,
  blocked: false,
};

describe("Adjustments", () => {
  it("shows a suggestion with the numbers, the rule and the workouts it used, and no accept button", () => {
    render(<Adjustments adjustments={{ ...none, suggestions: [suggestion] }} names={names} />);
    const item = screen.getByTestId("suggestion");
    expect(item.getAttribute("data-rule-id")).toBe("progress.two_full_sessions");
    expect(within(item).getByText(/Monday: Bodyweight Squat/)).toBeTruthy();
    expect(within(item).getByTestId("suggestion-change").textContent).toBe(
      "3 × 10 reps → 3 × 11 reps",
    );
    expect(within(item).getByTestId("suggestion-summary").textContent).toBe(suggestion.summary);
    const cited = within(item).getAllByTestId("cited-session");
    expect(cited).toHaveLength(2);
    expect(cited[0]!.textContent).toContain("3 Dec 2026");
    expect(cited[1]!.textContent).toContain("you rated it 6/10");
    expect(within(cited[0]!).getByRole("link").getAttribute("href")).toBe(
      `/app/workouts/${S2}/summary`,
    );
    // storing it is a proposal; accepting is a separate act
    expect(screen.getByRole("button", { name: "Review these changes" })).toHaveProperty(
      "disabled",
      false,
    );
    expect(screen.queryByRole("button", { name: /Accept/ })).toBeNull();
    expect(screen.getByText(/your plan stays as it is until you accept/i)).toBeTruthy();
  });

  it("explains what the rules need when there is nothing to suggest", () => {
    render(<Adjustments adjustments={none} names={names} />);
    expect(screen.getByTestId("no-suggestions").textContent).toMatch(/last two recorded workouts/);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("disables the button while another change waits, and says why", () => {
    render(
      <Adjustments
        adjustments={{ ...none, suggestions: [suggestion], blocked: true }}
        names={names}
      />,
    );
    expect(screen.getByTestId("blocked-note").textContent).toMatch(/waiting for your decision/);
    expect(screen.getByRole("button", { name: "Review these changes" })).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("shows what a waiting proposal cited, and cannot make another", () => {
    render(
      <Adjustments
        adjustments={{
          ...none,
          suggestions: [suggestion],
          blocked: true,
          pending: { plan_id: PLAN, citations: [citation] },
        }}
        names={names}
      />,
    );
    const pending = screen.getByTestId("pending-adjustments");
    expect(within(pending).getByText(/does not change until you accept/)).toBeTruthy();
    expect(within(pending).getAllByTestId("cited-session")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Review these changes" })).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("says so when the cited workouts were deleted", () => {
    render(
      <Adjustments
        adjustments={{
          ...none,
          blocked: true,
          pending: { plan_id: PLAN, citations: [{ ...citation, sessions: [] }] },
        }}
        names={names}
      />,
    );
    expect(screen.getByTestId("citations-gone").textContent).toMatch(/have been deleted/);
  });
});
