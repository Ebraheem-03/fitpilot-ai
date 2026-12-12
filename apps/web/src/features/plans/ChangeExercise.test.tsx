// @vitest-environment jsdom
import type { PlannedExercise } from "@fitpilot/exercise-contracts";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChangeState } from "./change-state";

const action = vi.fn<(prev: ChangeState, form: FormData) => Promise<ChangeState>>();
vi.mock("./actions", () => ({
  proposeChangeAction: (prev: ChangeState, form: FormData) => action(prev, form),
}));

const { ChangeExercise } = await import("./ChangeExercise");

const squat: PlannedExercise = {
  exercise_id: "bodyweight_squat",
  sets: 3,
  reps: 10,
  duration_s: null,
  rest_s: 60,
  progression: "Add a rep.",
};
const plank: PlannedExercise = {
  exercise_id: "plank",
  sets: 2,
  reps: null,
  duration_s: 30,
  rest_s: 45,
  progression: "Add five seconds.",
};
const options = [
  { id: "reverse_lunge", name: "Reverse Lunge" },
  { id: "push_up", name: "Push-up" },
];

const ui = (planned = squat, blocked = false) => (
  <ChangeExercise
    day="monday"
    planned={planned}
    name={planned === squat ? "Bodyweight Squat" : "Plank"}
    swapOptions={options}
    blocked={blocked}
  />
);
const open = async () =>
  userEvent.click(screen.getByRole("button", { name: /Change this exercise/ }));
const sent = (call: number) => action.mock.calls[call]![1];

beforeEach(() => action.mockReset());
afterEach(cleanup);

describe("ChangeExercise", () => {
  it("is a button first, named for its exercise, and opens a form prefilled with the plan", async () => {
    render(ui());
    expect(screen.queryByTestId("change-form")).toBeNull();
    expect(
      screen.getByRole("button", { name: "Change this exercise: Bodyweight Squat" }),
    ).toBeTruthy();
    await open();
    expect((screen.getByLabelText("Sets") as HTMLInputElement).value).toBe("3");
    expect((screen.getByLabelText("Reps per set") as HTMLInputElement).value).toBe("10");
    expect((screen.getByLabelText("Rest between sets (s)") as HTMLInputElement).value).toBe("60");
    expect(screen.queryByLabelText("Seconds per set")).toBeNull();
  });

  it("asks for seconds, not reps, for a timed exercise", async () => {
    render(ui(plank));
    await open();
    expect((screen.getByLabelText("Seconds per set") as HTMLInputElement).value).toBe("30");
    expect(screen.queryByLabelText("Reps per set")).toBeNull();
  });

  it("is disabled while another change waits for a decision", () => {
    render(ui(squat, true));
    const button = screen.getByRole("button", {
      name: /Change this exercise/,
    }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.getAttribute("aria-describedby")).toBeTruthy();
  });

  it("sends an adjustment with the day, the exercise, the numbers and one idempotency key", async () => {
    action.mockResolvedValue({ status: "idle" });
    render(ui());
    await open();
    const sets = screen.getByLabelText("Sets");
    await userEvent.clear(sets);
    await userEvent.type(sets, "4");
    await userEvent.type(screen.getByLabelText("Why? (optional)"), "Too easy");
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));

    const form = sent(0);
    expect(Object.fromEntries(form.entries())).toMatchObject({
      kind: "adjust",
      day_of_week: "monday",
      exercise_id: "bodyweight_squat",
      sets: "4",
      reps: "10",
      rest_s: "60",
      reason: "Too easy",
    });
    expect(String(form.get("idempotency_key"))).toMatch(/^[A-Za-z0-9_.:-]{8,128}$/);
    // a retry of the same intent reuses the key
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));
    expect(sent(1).get("idempotency_key")).toBe(sent(0).get("idempotency_key"));
  });

  it("swap mode offers only the options it was given and sends no numbers", async () => {
    action.mockResolvedValue({ status: "idle" });
    render(ui());
    await open();
    await userEvent.click(screen.getByRole("radio", { name: "Swap for another exercise" }));
    const select = screen.getByLabelText("New exercise");
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Choose an exercise", "Reverse Lunge", "Push-up"]);
    expect(screen.queryByLabelText("Sets")).toBeNull();
    await userEvent.selectOptions(select, "reverse_lunge");
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));
    expect(Object.fromEntries(sent(0).entries())).toMatchObject({
      kind: "swap",
      new_exercise_id: "reverse_lunge",
    });
    expect(sent(0).get("sets")).toBeNull();
  });

  it("shows the validator's reasons when the change is refused, and says nothing was saved", async () => {
    action.mockResolvedValue({
      status: "error",
      code: "invalid",
      retryAfterS: null,
      issues: [
        {
          code: "session_length",
          message: "monday: estimated 54.5 min exceeds session_minutes 45",
        },
      ],
    });
    render(ui());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("nothing was saved");
    expect(within(screen.getByTestId("change-issues")).getByRole("listitem").textContent).toContain(
      "longer than the time you have",
    );
    expect(alert.textContent).toContain("estimated 54.5 min");
  });

  it("points at the pending change while it waits, uses a new key for the next intent, and stops talking about it once decided", async () => {
    action.mockResolvedValue({ status: "proposed", planId: "p2", version: 2, replayed: false });
    const { rerender } = render(ui());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));
    await vi.waitFor(() => expect(action).toHaveBeenCalledTimes(1));
    // the page re-renders with the proposal pending
    rerender(ui(squat, true));
    expect((await screen.findByTestId("change-proposed")).textContent).toContain(
      "version 2 is waiting for your decision",
    );
    // accepted or declined: the stale note goes away
    rerender(ui(squat, false));
    expect(screen.queryByTestId("change-proposed")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Review the change" }));
    expect(sent(1).get("idempotency_key")).not.toBe(sent(0).get("idempotency_key"));
  });

  it("can be closed again", async () => {
    render(ui());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("change-form")).toBeNull();
  });
});
