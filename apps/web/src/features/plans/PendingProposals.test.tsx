// @vitest-environment jsdom
import type { TrainingPlanResource } from "@fitpilot/exercise-contracts";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ExerciseIndex } from "./PlanView";

vi.mock("./actions", () => ({ decideProposalAction: vi.fn() }));
const { PendingProposals } = await import("./PendingProposals");

afterEach(cleanup);

const squat = {
  exercise_id: "bodyweight_squat",
  sets: 3,
  reps: 10,
  duration_s: null,
  rest_s: 60,
  progression: "Add a rep.",
};
const exercises: ExerciseIndex = new Map([
  [
    "bodyweight_squat",
    { id: "bodyweight_squat", name: "Bodyweight Squat", hasDemo: true, tracked: true },
  ],
]);
const proposal = (source: string, reason: string | null) =>
  ({
    id: `${source}-id`,
    version: 3,
    status: "proposed",
    source,
    reason,
    changes: [
      { kind: "adjust", day_of_week: "monday", before: squat, after: { ...squat, reps: 11 } },
    ],
  }) as unknown as TrainingPlanResource;

describe("PendingProposals", () => {
  it("renders nothing when nothing waits", () => {
    const { container } = render(<PendingProposals proposals={[]} exercises={exercises} />);
    expect(container.innerHTML).toBe("");
  });

  it("shows who suggested it, why, what it changes and accept / decline, and says it is not the plan yet", () => {
    render(
      <PendingProposals
        proposals={[proposal("adjustment_rule", "All sets completed in your last two workouts.")]}
        exercises={exercises}
      />,
    );
    expect(screen.getByText(/Nothing here is part of your plan until you accept it/)).toBeTruthy();
    const item = screen.getByTestId("pending-proposal");
    expect(item.getAttribute("data-plan-source")).toBe("adjustment_rule");
    expect(within(item).getByText("Suggested from your workout history")).toBeTruthy();
    expect(within(item).getByTestId("proposal-reason").textContent).toBe(
      "Why: All sets completed in your last two workouts.",
    );
    expect(within(item).getByTestId("change-summary").textContent).toContain(
      "3 × 10 reps → 3 × 11 reps",
    );
    expect(within(item).getByRole("button", { name: "Accept this change" })).toBeTruthy();
    expect(within(item).getByRole("button", { name: "Decline" })).toBeTruthy();
  });

  it("omits the reason line when the member gave none", () => {
    render(
      <PendingProposals
        proposals={[proposal("member_modification", null)]}
        exercises={exercises}
      />,
    );
    expect(screen.queryByTestId("proposal-reason")).toBeNull();
    expect(screen.getByText("Changed by you")).toBeTruthy();
  });
});
