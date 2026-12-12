// @vitest-environment jsdom
import type { ChatConsentStatus, CoachMessage, CoachReply } from "@fitpilot/exercise-contracts";
import { CoachMessage as CoachMessageSchema } from "@fitpilot/exercise-contracts";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ActionResult, SendResult } from "./state";

const send =
  vi.fn<
    (input: { key: string; message: string; conversationId: string | null }) => Promise<SendResult>
  >();
const grant = vi.fn<() => Promise<ActionResult>>();
const withdraw = vi.fn<() => Promise<ActionResult>>();
const deleteAll = vi.fn<() => Promise<ActionResult>>();
const deleteOne = vi.fn<(id: string) => Promise<ActionResult>>();
vi.mock("./actions", () => ({
  sendCoachMessageAction: (i: Parameters<typeof send>[0]) => send(i),
  grantChatConsentAction: () => grant(),
  withdrawChatConsentAction: () => withdraw(),
  deleteAllConversationsAction: () => deleteAll(),
  deleteConversationAction: (id: string) => deleteOne(id),
}));
const replace = vi.fn();
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, refresh }) }));

const { Chat } = await import("./Chat");
const { ChatConsent } = await import("./ChatConsent");
const { MessageView } = await import("./MessageView");

const NOW = "2026-12-12T10:00:00+00:00";
const PLAN_ID = "8f8e0a52-61c3-4c3f-9a4e-3c1f6f7a1b2c";
const CONV = "9a1e0a52-61c3-4c3f-9a4e-3c1f6f7a1b2c";
const SESSION = "7b2e0a52-61c3-4c3f-9a4e-3c1f6f7a1b2c";

const msg = (m: Partial<CoachMessage>): CoachMessage =>
  CoachMessageSchema.parse({
    id: null,
    role: "assistant",
    content: "Monday is a full-body day.",
    created_at: NOW,
    outcome: "answer",
    cited_cues: [],
    proposal: null,
    proposal_error: null,
    ...m,
  });

const reply = (assistant: Partial<CoachMessage>, stored = false): CoachReply => ({
  conversation_id: stored ? CONV : null,
  stored,
  member_message: msg({
    role: "member",
    content: "What is on Monday?",
    outcome: null,
    id: stored ? PLAN_ID : null,
  }),
  assistant_message: msg({ ...assistant, id: stored ? SESSION : null }),
});

beforeEach(() => {
  for (const f of [send, grant, withdraw, deleteAll, deleteOne, replace, refresh]) f.mockReset();
});
afterEach(cleanup);

describe("MessageView (FR-09)", () => {
  it("shows a proposal as waiting, linking to the plan page where only the member decides", () => {
    render(
      <MessageView
        message={msg({
          outcome: "proposal",
          content: "Reverse Lunge could replace the squat.\n\nYour plan has not changed.",
          proposal: { plan_id: PLAN_ID, version: 2, status: "proposed" },
        })}
      />,
    );
    const note = screen.getByTestId("coach-proposal");
    expect(note.textContent).toContain("version 2");
    expect(note.textContent).toContain("waiting for your decision");
    expect(within(note).getByRole("link").getAttribute("href")).toBe("/app/plan#proposals-heading");
  });

  it("shows the status a proposal has now", () => {
    render(
      <MessageView
        message={msg({
          outcome: "proposal",
          proposal: { plan_id: PLAN_ID, version: 2, status: "active" },
        })}
      />,
    );
    expect(screen.getByTestId("coach-proposal-status").textContent).toContain("you accepted it");
    expect(screen.getByRole("link").getAttribute("href")).toBe(`/app/plan/${PLAN_ID}`);
  });

  it("says why nothing was proposed, with the validator's issues", () => {
    render(
      <MessageView
        message={msg({
          outcome: "proposal_not_made",
          proposal_error: {
            code: "plan_change_invalid",
            issues: [{ code: "equipment", message: "monday: dumbbell_row needs dumbbells" }],
          },
        })}
      />,
    );
    const box = screen.getByTestId("coach-proposal-not-made");
    expect(box.textContent).toContain("would break a rule of your plan");
    expect(box.textContent).toContain("needs dumbbells");
    expect(screen.queryByTestId("coach-proposal")).toBeNull();
  });

  it("shows a cited cue in the approved rule's words, not the model's", () => {
    render(
      <MessageView
        message={msg({
          content: "The camera showed a depth cue once.",
          cited_cues: [
            {
              rule_id: "squat.depth.shallow",
              message_id: "squat_depth_shallow_v1",
              exercise_id: "bodyweight_squat",
              session_id: SESSION,
              times_shown: 1,
              last_measurements: { min_knee_angle_deg: 131.4 },
            },
          ],
        })}
      />,
    );
    const cue = screen.getByTestId("coach-cited-cue");
    expect(cue.textContent).toContain("Try sitting a little deeper if it feels comfortable.");
    expect(cue.textContent).toContain("Smallest knee angle in the rep 131°");
    expect(within(cue).getByRole("link").getAttribute("href")).toBe(
      `/app/workouts/${SESSION}/summary`,
    );
  });

  it("an unknown cue shows no made-up explanation", () => {
    render(
      <MessageView
        message={msg({
          cited_cues: [
            {
              rule_id: "squat.made.up",
              message_id: "made_up_v1",
              exercise_id: "bodyweight_squat",
              session_id: SESSION,
              times_shown: 1,
              last_measurements: {},
            },
          ],
        })}
      />,
    );
    expect(screen.getByTestId("coach-cited-cue").textContent).toContain("A cue was shown.");
  });
});

describe("Chat (FR-09)", () => {
  it("sends, shows the API's reply and says when nothing was saved", async () => {
    send.mockResolvedValue({ status: "reply", reply: reply({}), replayed: false });
    render(<Chat conversationId={null} initialMessages={[]} saving={false} />);
    await userEvent.type(screen.getByLabelText("Your message"), "What is on Monday?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.getAllByTestId("coach-message")).toHaveLength(2));
    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({ message: "What is on Monday?", conversationId: null }),
    );
    expect(screen.getByTestId("coach-unsaved").textContent).toContain("saving chats is off");
    expect(replace).not.toHaveBeenCalled();
  });

  it("retries with the same key after a failure, and uses a new key for the next message", async () => {
    send
      .mockResolvedValueOnce({ status: "error", code: "coach_busy", retryAfterS: 30 })
      .mockResolvedValueOnce({ status: "reply", reply: reply({}), replayed: false })
      .mockResolvedValueOnce({ status: "reply", reply: reply({}), replayed: false });
    render(<Chat conversationId={null} initialMessages={[]} saving={false} />);
    const input = screen.getByLabelText("Your message");
    await userEvent.type(input, "What is on Monday?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect((await screen.findByTestId("coach-error")).textContent).toContain("busy");
    expect(screen.queryByTestId("coach-message")).toBeNull(); // nothing invented on failure
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.getAllByTestId("coach-message")).toHaveLength(2));
    await userEvent.type(input, "And Friday?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(3));
    const keys = send.mock.calls.map(([i]) => i.key);
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("after a refused key, sending again uses a new key", async () => {
    send
      .mockResolvedValueOnce({ status: "error", code: "idempotency_key_reused", retryAfterS: null })
      .mockResolvedValueOnce({ status: "reply", reply: reply({}), replayed: false });
    render(<Chat conversationId={null} initialMessages={[]} saving={false} />);
    await userEvent.type(screen.getByLabelText("Your message"), "What is on Monday?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect((await screen.findByTestId("coach-error")).textContent).toContain("send it again");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls[1]![0].key).not.toBe(send.mock.calls[0]![0].key);
  });

  it("opens the saved conversation after the first stored reply", async () => {
    send.mockResolvedValue({ status: "reply", reply: reply({}, true), replayed: false });
    render(<Chat conversationId={null} initialMessages={[]} saving />);
    await userEvent.type(screen.getByLabelText("Your message"), "What is on Monday?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(`/app/assistant?c=${CONV}`, {
        scroll: false,
      }),
    );
    expect(screen.queryByTestId("coach-unsaved")).toBeNull();
  });
});

describe("ChatConsent (ADR-0014)", () => {
  const off: ChatConsentStatus = {
    consented_at: null,
    version: null,
    current_version: 1,
    active: false,
  };
  const on: ChatConsentStatus = { consented_at: NOW, version: 1, current_version: 1, active: true };

  it("explains that nothing is saved without consent, and can turn saving on", async () => {
    grant.mockResolvedValue({ ok: true });
    render(<ChatConsent consent={off} hasSaved={false} />);
    expect(screen.getByTestId("chat-consent").textContent).toContain("works without saving");
    await userEvent.click(screen.getByRole("button", { name: "Save my chats" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(grant).toHaveBeenCalledTimes(1);
  });

  it("states the retention and lets the member stop saving", async () => {
    withdraw.mockResolvedValue({ ok: true });
    render(<ChatConsent consent={on} hasSaved />);
    expect(screen.getByTestId("chat-consent").textContent).toContain("90 days");
    await userEvent.click(screen.getByRole("button", { name: "Stop saving my chats" }));
    await waitFor(() => expect(withdraw).toHaveBeenCalledTimes(1));
  });

  it("deleting every saved chat takes a second click", async () => {
    deleteAll.mockResolvedValue({ ok: true });
    render(<ChatConsent consent={on} hasSaved />);
    await userEvent.click(screen.getByRole("button", { name: "Delete all saved chats" }));
    expect(deleteAll).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete all saved chats" }));
    await waitFor(() => expect(deleteAll).toHaveBeenCalledTimes(1));
    expect(replace).toHaveBeenCalledWith("/app/assistant");
  });

  it("reports a failure instead of pretending it worked", async () => {
    grant.mockResolvedValue({ ok: false });
    render(<ChatConsent consent={off} hasSaved={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Save my chats" }));
    expect((await screen.findByRole("alert")).textContent).toContain("couldn't turn saving on");
    expect(refresh).not.toHaveBeenCalled();
  });
});
