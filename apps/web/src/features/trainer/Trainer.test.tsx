// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SAFETY_NOTICE } from "@/lib/gym-labels";
import { expectNoAxeViolations } from "@/lib/testing/axe";
import { tabTo } from "@/lib/testing/keyboard";
import {
  ESCALATION,
  MEMBER,
  MEMBER_2,
  escalation,
  planResource,
  trainerDetail,
  trainerMember,
} from "@/lib/testing/gym-fixtures";
import type { QueueResult, RaiseState, TrainerChangeState } from "./state";

const change = vi.fn<(p: TrainerChangeState, f: FormData) => Promise<TrainerChangeState>>();
const acknowledge = vi.fn<(id: string) => Promise<QueueResult>>();
const resolve =
  vi.fn<
    (i: { escalationId: string; resolutionCode: string; note: string }) => Promise<QueueResult>
  >();
const raise = vi.fn<(p: RaiseState, f: FormData) => Promise<RaiseState>>();
vi.mock("./actions", () => ({
  changeMemberPlanAction: (p: TrainerChangeState, f: FormData) => change(p, f),
  acknowledgeAction: (id: string) => acknowledge(id),
  resolveAction: (i: Parameters<typeof resolve>[0]) => resolve(i),
  raiseEscalationAction: (p: RaiseState, f: FormData) => raise(p, f),
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const { MemberList } = await import("./MemberList");
const { EscalationQueue } = await import("./EscalationQueue");
const { RaiseEscalation } = await import("./RaiseEscalation");
const { TrainerChangePlan } = await import("./TrainerChangePlan");
const { TrainerPlanVersions } = await import("./TrainerPlanVersions");
const { RecentWorkouts } = await import("./RecentWorkouts");
const { SummaryView } = await import("../workouts/SummaryView");

beforeEach(() => {
  for (const m of [change, acknowledge, resolve, raise, refresh]) m.mockReset();
});
afterEach(cleanup);

const names = new Map([
  ["bodyweight_squat", "Bodyweight Squat"],
  ["plank", "Plank"],
]);

describe("MemberList", () => {
  it("lists assigned members with training facts and links to each, axe-clean", async () => {
    const { container } = render(
      <MemberList
        members={[
          trainerMember(),
          trainerMember({
            member_id: MEMBER_2,
            display_name: null,
            last_completed_at: null,
            plan_status: "needs_review",
            open_escalations: 0,
          }),
        ]}
      />,
    );
    const [sam, unnamed] = screen.getAllByTestId("trainer-member-row");
    expect(within(sam!).getByRole("link", { name: "Sam" }).getAttribute("href")).toBe(
      `/app/trainer/members/${MEMBER}`,
    );
    expect(Array.from(sam!.querySelectorAll("td")).map((td) => td.textContent)).toEqual([
      "Active",
      "10 Dec 2026",
      "4",
      "1",
      "Active plan",
    ]);
    expect(unnamed!.textContent).toContain("Unnamed member");
    expect(unnamed!.textContent).toContain("None yet");
    expect(unnamed!.textContent).toContain("Plan needs review");
    await expectNoAxeViolations(container);
  });

  it("has an empty state that says why members may be missing", () => {
    render(<MemberList members={[]} />);
    expect(screen.getByTestId("no-members").textContent).toMatch(/haven't agreed to share/);
  });
});

describe("EscalationQueue", () => {
  const who = new Map([[MEMBER, "Sam"]]);

  it("shows open and acknowledged items with the member's note, axe-clean", async () => {
    const { container } = render(
      <EscalationQueue
        escalations={[
          escalation(),
          escalation({ id: MEMBER_2, status: "resolved", resolution_code: "advice_given" }),
        ]}
        names={who}
      />,
    );
    const items = screen.getAllByTestId("escalation");
    expect(items).toHaveLength(1);
    expect(within(items[0]!).getByRole("heading").textContent).toBe("Sam: Plan too hard");
    expect(items[0]!.textContent).toContain("Mondays are too long.");
    await expectNoAxeViolations(container);
  });

  it("acknowledges an open escalation and refreshes", async () => {
    acknowledge.mockResolvedValue({ ok: true });
    render(<EscalationQueue escalations={[escalation()]} names={who} />);
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    expect(acknowledge).toHaveBeenCalledWith(ESCALATION);
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("resolves with a fixed code and a note for the member", async () => {
    resolve.mockResolvedValue({ ok: true });
    render(<EscalationQueue escalations={[escalation({ status: "acknowledged" })]} names={who} />);
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Resolution"), "advice_given");
    await userEvent.type(
      screen.getByLabelText("Note for the member (optional)"),
      "Rest a day between sessions.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    expect(resolve).toHaveBeenCalledWith({
      escalationId: ESCALATION,
      resolutionCode: "advice_given",
      note: "Rest a day between sessions.",
    });
  });

  it("shows a refusal and does not refresh", async () => {
    resolve.mockResolvedValue({ ok: false, code: "escalation_resolved" });
    render(<EscalationQueue escalations={[escalation()]} names={who} />);
    await userEvent.selectOptions(screen.getByLabelText("Resolution"), "no_change_needed");
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "This escalation is already resolved.",
    );
    expect(refresh).not.toHaveBeenCalled();
  });

  it("tells the trainer what a member with pain was told, and has an empty state", () => {
    render(
      <EscalationQueue
        escalations={[escalation({ reason_code: "pain_or_discomfort", note: null })]}
        names={who}
      />,
    );
    expect(screen.getByRole("note").textContent).toContain(SAFETY_NOTICE);
    cleanup();
    render(<EscalationQueue escalations={[]} names={who} />);
    expect(screen.getByTestId("no-escalations")).toBeTruthy();
  });
});

describe("RaiseEscalation", () => {
  it("raises one for a chosen member with a fixed reason, axe-clean", async () => {
    raise.mockResolvedValue({ status: "raised" });
    const { container } = render(
      <RaiseEscalation
        members={[
          { member_id: MEMBER, display_name: "Sam" },
          { member_id: MEMBER_2, display_name: "Kim" },
        ]}
      />,
    );
    await expectNoAxeViolations(container);
    await userEvent.selectOptions(screen.getByLabelText("Member"), MEMBER_2);
    await userEvent.selectOptions(screen.getByLabelText("Reason"), "technique_question");
    await userEvent.type(screen.getByLabelText("Note (optional)"), "Check the depth.");
    await userEvent.click(screen.getByRole("button", { name: "Raise escalation" }));
    await screen.findByText("Escalation raised. It is in your queue.");
    expect(Object.fromEntries(raise.mock.calls[0]![1])).toEqual({
      member_id: MEMBER_2,
      reason_code: "technique_question",
      note: "Check the depth.",
    });
  });

  it("fixes the member when there is only one", () => {
    render(<RaiseEscalation members={[{ member_id: MEMBER, display_name: "Sam" }]} />);
    expect(screen.queryByLabelText("Member")).toBeNull();
  });
});

describe("TrainerChangePlan", () => {
  const ui = () => (
    <TrainerChangePlan
      memberId={MEMBER}
      memberName="Sam"
      plan={planResource().plan!}
      names={names}
      swapOptions={[
        { id: "reverse_lunge", name: "Reverse Lunge" },
        { id: "bodyweight_squat", name: "Bodyweight Squat" },
      ]}
    />
  );

  it("prefills the chosen exercise and is axe-clean", async () => {
    const { container } = render(ui());
    expect((screen.getByLabelText("Reps per set") as HTMLInputElement).value).toBe("10");
    await userEvent.selectOptions(screen.getByLabelText("Exercise to change"), "monday|plank");
    expect((screen.getByLabelText("Seconds per set") as HTMLInputElement).value).toBe("30");
    expect(screen.queryByLabelText("Reps per set")).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("requires a reason and sends the edit with one idempotency key per intent", async () => {
    change.mockResolvedValue({ status: "changed", version: 4, replayed: false });
    render(ui());
    const reason = screen.getByLabelText("Reason (shown to Sam)") as HTMLInputElement;
    expect(reason.required).toBe(true);
    expect(reason.maxLength).toBe(200);
    await userEvent.clear(screen.getByLabelText("Sets"));
    await userEvent.type(screen.getByLabelText("Sets"), "2");
    await userEvent.type(reason, "Shorter Mondays.");
    await userEvent.click(screen.getByRole("button", { name: "Change plan" }));
    expect((await screen.findByTestId("trainer-change-done")).textContent).toBe(
      "Saved: version 4 is now Sam's plan.",
    );
    const sent = Object.fromEntries(change.mock.calls[0]![1]);
    expect(sent).toMatchObject({
      member_id: MEMBER,
      target: "monday|bodyweight_squat",
      kind: "adjust",
      sets: "2",
      reps: "10",
      rest_s: "60",
      reason: "Shorter Mondays.",
    });
    expect(String(sent.idempotency_key)).toMatch(/^[0-9a-f-]{36}$/);
    await userEvent.type(reason, "Again.");
    await userEvent.click(screen.getByRole("button", { name: "Change plan" }));
    const second = Object.fromEntries(change.mock.calls[1]![1]);
    expect(second.idempotency_key).not.toBe(sent.idempotency_key);
  });

  it("keeps the key for a retry after a failure and lists the validator's issues", async () => {
    change.mockResolvedValue({
      status: "error",
      code: "invalid",
      issues: [{ code: "equipment", message: "reverse_lunge needs nothing; plank is fine" }],
      retryAfterS: null,
    });
    render(ui());
    await userEvent.click(screen.getByLabelText("Swap for another exercise"));
    await userEvent.selectOptions(screen.getByLabelText("New exercise"), "reverse_lunge");
    expect(screen.queryByRole("option", { name: "Bodyweight Squat" })).toBeNull();
    await userEvent.type(screen.getByLabelText("Reason (shown to Sam)"), "Knee-friendlier.");
    await userEvent.click(screen.getByRole("button", { name: "Change plan" }));
    expect((await screen.findByRole("alert")).textContent).toContain("nothing was saved");
    await userEvent.click(screen.getByRole("button", { name: "Change plan" }));
    const [first, retry] = change.mock.calls.map((c) => Object.fromEntries(c[1]));
    expect(first).toMatchObject({ kind: "swap", new_exercise_id: "reverse_lunge" });
    expect(retry!.idempotency_key).toBe(first!.idempotency_key);
  });
});

describe("TrainerPlanVersions and RecentWorkouts", () => {
  it("labels a trainer's version and shows the reason, axe-clean", async () => {
    const detail = trainerDetail();
    const { container } = render(
      <>
        <TrainerPlanVersions versions={detail.plan_versions} />
        <RecentWorkouts sessions={detail.recent_sessions} detail={() => <p>Full summary</p>} />
      </>,
    );
    const [latest, older] = screen.getAllByTestId("trainer-plan-version-source");
    expect(latest!.textContent).toBe("Changed by trainer. Why: Shorter Mondays.");
    expect(older!.textContent).toBe("Generated");
    expect(screen.getByTestId("recent-workout").textContent).toContain("felt 6 out of 10");
    await expectNoAxeViolations(container);
  });

  it("have empty states", () => {
    render(
      <>
        <TrainerPlanVersions versions={[]} />
        <RecentWorkouts sessions={[]} detail={() => null} />
      </>,
    );
    expect(screen.getByText("No plan versions yet.")).toBeTruthy();
    expect(screen.getByTestId("no-workouts")).toBeTruthy();
  });

  it("render the shared summary without any note: the API sends the trainer none", () => {
    const [session] = trainerDetail().recent_sessions;
    expect(session).not.toHaveProperty("note");
    render(<SummaryView summary={session!} names={Object.fromEntries(names)} />);
    expect(screen.getByTestId("session-summary")).toBeTruthy();
    expect(screen.queryByTestId("summary-note")).toBeNull();
    expect(screen.queryByText(/note/i)).toBeNull();
  });
});

describe("keyboard only (WCAG 2.1.1)", () => {
  const who = new Map([[MEMBER, "Sam"]]);

  it("reaches each member's page link with Tab", async () => {
    const user = userEvent.setup();
    render(<MemberList members={[trainerMember()]} />);
    await tabTo(user, screen.getByRole("link", { name: "Sam" }));
  });

  it("acknowledges and resolves an escalation with Tab, Enter and Space", async () => {
    const user = userEvent.setup();
    acknowledge.mockResolvedValue({ ok: true });
    resolve.mockResolvedValue({ ok: true });
    render(<EscalationQueue escalations={[escalation()]} names={who} />);
    await tabTo(user, screen.getByRole("link", { name: "Open Sam's training" }));
    await tabTo(user, screen.getByRole("button", { name: "Acknowledge" }));
    await user.keyboard("{Enter}");
    expect(acknowledge).toHaveBeenCalledWith(ESCALATION);

    const resolution = screen.getByLabelText("Resolution");
    await tabTo(user, resolution);
    await user.selectOptions(resolution, "advice_given"); // native select: arrow keys in a browser
    await tabTo(user, screen.getByLabelText("Note for the member (optional)"));
    await user.keyboard("Rest a day.");
    await tabTo(user, screen.getByRole("button", { name: "Resolve" }));
    await user.keyboard(" ");
    expect(resolve).toHaveBeenCalledWith({
      escalationId: ESCALATION,
      resolutionCode: "advice_given",
      note: "Rest a day.",
    });
  });

  it("raises an escalation without a pointer", async () => {
    const user = userEvent.setup();
    raise.mockResolvedValue({ status: "raised" });
    render(<RaiseEscalation members={[{ member_id: MEMBER, display_name: "Sam" }]} />);
    const reason = screen.getByLabelText("Reason");
    await tabTo(user, reason);
    await user.selectOptions(reason, "technique_question");
    await tabTo(user, screen.getByLabelText("Note (optional)"));
    await user.keyboard("Check the depth.");
    await tabTo(user, screen.getByRole("button", { name: "Raise escalation" }));
    await user.keyboard("{Enter}");
    await screen.findByText("Escalation raised. It is in your queue.");
    expect(Object.fromEntries(raise.mock.calls[0]![1])).toMatchObject({
      reason_code: "technique_question",
      note: "Check the depth.",
    });
  });

  it("changes a member's plan by typing the reason and pressing Enter", async () => {
    const user = userEvent.setup();
    change.mockResolvedValue({ status: "changed", version: 4, replayed: false });
    render(
      <TrainerChangePlan
        memberId={MEMBER}
        memberName="Sam"
        plan={planResource().plan!}
        names={names}
        swapOptions={[{ id: "reverse_lunge", name: "Reverse Lunge" }]}
      />,
    );
    const sets = screen.getByLabelText("Sets");
    await tabTo(user, sets);
    await user.keyboard("{Control>}a{/Control}2");
    await tabTo(user, screen.getByLabelText("Reason (shown to Sam)"));
    await user.keyboard("Shorter Mondays.{Enter}");
    expect((await screen.findByTestId("trainer-change-done")).textContent).toBe(
      "Saved: version 4 is now Sam's plan.",
    );
    expect(Object.fromEntries(change.mock.calls[0]![1])).toMatchObject({
      kind: "adjust",
      sets: "2",
      reason: "Shorter Mondays.",
    });
    await tabTo(user, screen.getByRole("button", { name: "Change plan" }));
  });
});
