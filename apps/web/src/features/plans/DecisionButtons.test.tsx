// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DecisionState } from "./change-state";

const action = vi.fn<(prev: DecisionState, form: FormData) => Promise<DecisionState>>();
vi.mock("./actions", () => ({
  decideProposalAction: (prev: DecisionState, form: FormData) => action(prev, form),
}));

const { DecisionButtons } = await import("./DecisionButtons");

beforeEach(() => action.mockReset());
afterEach(cleanup);

describe("DecisionButtons", () => {
  it("sends the plan id and the decision that was pressed", async () => {
    action.mockResolvedValue({ status: "idle" });
    render(<DecisionButtons planId="plan-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Accept this change" }));
    expect(action.mock.calls[0]![1].get("plan_id")).toBe("plan-1");
    expect(action.mock.calls[0]![1].get("decision")).toBe("confirm");
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect(action.mock.calls[1]![1].get("decision")).toBe("decline");
  });

  it("says the plan changed only after the server confirmed it, and locks the buttons", async () => {
    action.mockResolvedValue({ status: "confirmed", version: 4 });
    render(<DecisionButtons planId="plan-1" />);
    expect(screen.queryByTestId("decision-confirmed")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Accept this change" }));
    expect((await screen.findByTestId("decision-confirmed")).textContent).toContain(
      "version 4 is now your plan",
    );
    expect((screen.getByRole("button", { name: "Decline" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it("says a declined change leaves the plan unchanged", async () => {
    action.mockResolvedValue({ status: "declined", version: 4 });
    render(<DecisionButtons planId="plan-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect((await screen.findByTestId("decision-declined")).textContent).toContain(
      "Your plan is unchanged",
    );
  });

  it("explains why accepting was refused", async () => {
    action.mockResolvedValue({
      status: "error",
      code: "invalid",
      retryAfterS: null,
      issues: [{ code: "equipment", message: "monday: dumbbell_row needs dumbbells" }],
    });
    render(<DecisionButtons planId="plan-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Accept this change" }));
    const error = await screen.findByTestId("decision-error-invalid");
    expect(error.textContent).toContain("nothing was saved");
    expect(error.textContent).toContain("equipment you did not say you have");
    expect(screen.queryByTestId("decision-confirmed")).toBeNull();
  });

  it("explains a proposal that is no longer waiting", async () => {
    action.mockResolvedValue({
      status: "error",
      code: "proposal_not_pending",
      retryAfterS: null,
      issues: [],
    });
    render(<DecisionButtons planId="plan-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Accept this change" }));
    expect(
      (await screen.findByTestId("decision-error-proposal_not_pending")).textContent,
    ).toContain("not waiting for a decision");
  });
});
