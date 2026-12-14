// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SAFETY_NOTICE, SHARING_SCOPE } from "@/lib/gym-labels";
import { expectNoAxeViolations } from "@/lib/testing/axe";
import { GYM, memberEscalation, myGym } from "@/lib/testing/gym-fixtures";
import type { ActionResult, AskState, JoinState } from "./state";

const join = vi.fn<(prev: JoinState, form: FormData) => Promise<JoinState>>();
const ask = vi.fn<(prev: AskState, form: FormData) => Promise<AskState>>();
const leave = vi.fn<(gymId: string) => Promise<ActionResult>>();
vi.mock("./actions", () => ({
  joinGymAction: (p: JoinState, f: FormData) => join(p, f),
  askTrainerAction: (p: AskState, f: FormData) => ask(p, f),
  leaveGymAction: (id: string) => leave(id),
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const { JoinGymForm } = await import("./JoinGymForm");
const { MyGymCard } = await import("./MyGymCard");
const { AskTrainer } = await import("./AskTrainer");
const { MyRequests } = await import("./MyRequests");

beforeEach(() => {
  join.mockReset();
  ask.mockReset();
  leave.mockReset();
  refresh.mockReset();
});
afterEach(cleanup);

describe("JoinGymForm", () => {
  it("labels every field, says what trainers see and is axe-clean", async () => {
    const { container } = render(<JoinGymForm />);
    expect(screen.getByLabelText("Join code")).toBeTruthy();
    expect(screen.getByLabelText("Your name at this gym")).toBeTruthy();
    const consent = screen.getByRole("checkbox", {
      name: "I agree that this gym's trainers can see my training",
    });
    expect((consent as HTMLInputElement).required).toBe(true);
    expect(screen.getByTestId("sharing-scope").textContent).toContain(SHARING_SCOPE);
    expect(SHARING_SCOPE).toMatch(/plan.*workout summaries.*progress/);
    expect(SHARING_SCOPE).toMatch(/can't see your nutrition plans or your chats/);
    await expectNoAxeViolations(container);
  });

  it("sends the code, the name and the ticked consent, from the keyboard", async () => {
    join.mockResolvedValue({ status: "joined", gymName: "Demo Gym" });
    render(<JoinGymForm />);
    await userEvent.type(screen.getByLabelText("Join code"), "abcdefghjk");
    await userEvent.type(screen.getByLabelText("Your name at this gym"), "Sam");
    await userEvent.tab();
    await userEvent.keyboard(" ");
    await userEvent.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Join gym" }));
    await userEvent.keyboard("{Enter}");
    await screen.findByText("You joined Demo Gym.");
    expect(join).toHaveBeenCalledTimes(1);
    const form = join.mock.calls[0]![1];
    expect(Object.fromEntries(form)).toEqual({
      join_code: "abcdefghjk",
      display_name: "Sam",
      sharing_consent: "on",
    });
  });

  it("shows the API's refusal in plain words", async () => {
    join.mockResolvedValue({ status: "error", code: "gym_not_found" });
    render(<JoinGymForm />);
    await userEvent.type(screen.getByLabelText("Join code"), "ABCDEFGHJK");
    await userEvent.type(screen.getByLabelText("Your name at this gym"), "Sam");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Join gym" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "No gym has that code. Check it with your gym.",
    );
  });
});

describe("MyGymCard", () => {
  it("shows the gym, the member's status and trainer, and is axe-clean", async () => {
    const { container } = render(<MyGymCard membership={myGym()} />);
    expect(screen.getByRole("heading", { name: "Demo Gym" })).toBeTruthy();
    expect(screen.getByTestId("my-gym-your-trainer").textContent).toBe("Coach Alex");
    expect(screen.getByTestId("my-gym-membership").textContent).toBe("Active");
    await expectNoAxeViolations(container);
  });

  it("says when no trainer is assigned", () => {
    render(<MyGymCard membership={myGym({ trainer: null, status: "paused" })} />);
    expect(screen.getByTestId("my-gym-your-trainer").textContent).toBe("No trainer assigned yet");
    expect(screen.getByTestId("my-gym-membership").textContent).toBe("Paused");
  });

  it("leaves only after a second, explicit confirmation", async () => {
    leave.mockResolvedValue({ ok: true });
    render(<MyGymCard membership={myGym()} />);
    await userEvent.click(screen.getByRole("button", { name: "Leave gym" }));
    expect(leave).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Leave gym" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, leave Demo Gym" }));
    expect(leave).toHaveBeenCalledWith(GYM);
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("says so when leaving fails", async () => {
    leave.mockResolvedValue({ ok: false, code: "unknown" });
    render(<MyGymCard membership={myGym()} />);
    await userEvent.click(screen.getByRole("button", { name: "Leave gym" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, leave Demo Gym" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/couldn't take you out/);
    expect(refresh).not.toHaveBeenCalled();
  });
});

describe("AskTrainer", () => {
  it("opens a labelled form, and shows the fixed safety notice for pain before sending", async () => {
    const { container } = render(<AskTrainer gymId={GYM} trainerName="Coach Alex" open={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Ask my trainer" }));
    expect(screen.queryByTestId("safety-notice")).toBeNull();
    await userEvent.selectOptions(
      screen.getByLabelText("What is it about?"),
      "pain_or_discomfort",
    );
    expect(screen.getByTestId("safety-notice").textContent).toBe(SAFETY_NOTICE);
    await expectNoAxeViolations(container);
  });

  it("sends the reason, the note and the gym", async () => {
    ask.mockResolvedValue({
      status: "sent",
      escalation: memberEscalation({ reason_code: "plan_too_easy" }),
      existing: false,
    });
    render(<AskTrainer gymId={GYM} trainerName="Coach Alex" open={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Ask my trainer" }));
    await userEvent.selectOptions(screen.getByLabelText("What is it about?"), "plan_too_easy");
    await userEvent.type(
      screen.getByLabelText("Note for Coach Alex (optional)"),
      "Could do more reps.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Send request" }));
    await screen.findByTestId("open-request");
    expect(Object.fromEntries(ask.mock.calls[0]![1])).toEqual({
      gym_id: GYM,
      reason_code: "plan_too_easy",
      note: "Could do more reps.",
    });
    expect(screen.queryByRole("button", { name: "Ask my trainer" })).toBeNull();
  });

  it("shows the open request instead of offering a second one", () => {
    render(
      <AskTrainer
        gymId={GYM}
        trainerName="Coach Alex"
        open={memberEscalation({ status: "acknowledged" })}
      />,
    );
    expect(screen.queryByRole("button", { name: "Ask my trainer" })).toBeNull();
    expect(screen.getByTestId("open-request").textContent).toContain(
      "My plan is too hard: Your trainer has seen it",
    );
  });

  it("explains a refusal", async () => {
    ask.mockResolvedValue({ status: "error", code: "no_trainer" });
    render(<AskTrainer gymId={GYM} trainerName={null} open={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Ask my trainer" }));
    await userEvent.selectOptions(screen.getByLabelText("What is it about?"), "other");
    await userEvent.click(screen.getByRole("button", { name: "Send request" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/don't have a trainer/);
  });
});

describe("MyRequests", () => {
  it("lists status and the trainer's answer, and is axe-clean", async () => {
    const { container } = render(
      <MyRequests
        requests={[
          memberEscalation({
            status: "resolved",
            resolution_code: "advice_given",
            resolution_note: "Rest a day between sessions.",
            resolved_at: "2026-12-11T09:30:00+00:00",
          }),
          memberEscalation({ reason_code: "pain_or_discomfort", safety_notice: true }),
        ]}
      />,
    );
    const [answered, pain] = screen.getAllByTestId("my-request");
    expect(answered!.textContent).toContain("Answered · Advice given on 11 Dec 2026");
    expect(answered!.textContent).toContain("Your trainer wrote: Rest a day between sessions.");
    expect(pain!.textContent).toContain(SAFETY_NOTICE);
    await expectNoAxeViolations(container);
  });

  it("has an empty state", () => {
    render(<MyRequests requests={[]} />);
    expect(screen.getByTestId("no-requests")).toBeTruthy();
  });
});
