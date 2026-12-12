import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SendOutcome } from "@/lib/api-coach";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const sendCoachMessage =
  vi.fn<(key: string, message: string, conversationId: string | null) => Promise<SendOutcome>>();
const grantChatConsent = vi.fn<(version: number) => Promise<unknown>>();
const deleteConversation = vi.fn<(id: string) => Promise<boolean>>();
vi.mock("@/lib/api-coach", () => ({
  sendCoachMessage,
  grantChatConsent,
  withdrawChatConsent: vi.fn(),
  deleteConversation,
  deleteAllConversations: vi.fn(),
  isConversationId: (id: string) => /^[0-9a-f-]{36}$/.test(id),
}));

const { sendCoachMessageAction, grantChatConsentAction, deleteConversationAction } =
  await import("./actions");
const KEY = "4b1f9c0e-8a5d-4c1e-9f7a-2b3c4d5e6f70";
const CONV = "9a1e0a52-61c3-4c3f-9a4e-3c1f6f7a1b2c";

beforeEach(() => {
  sendCoachMessage.mockReset();
  grantChatConsent.mockReset();
  deleteConversation.mockReset();
  revalidatePath.mockClear();
});

describe("sendCoachMessageAction", () => {
  it("refuses a bad key, an empty or overlong message and a malformed conversation id", async () => {
    const unknown = { status: "error", code: "unknown", retryAfterS: null };
    for (const input of [
      { key: "x", message: "hi", conversationId: null },
      { key: KEY, message: "   ", conversationId: null },
      { key: KEY, message: "x".repeat(1001), conversationId: null },
      { key: KEY, message: "hi", conversationId: "../profiles" },
    ]) {
      expect(await sendCoachMessageAction(input)).toEqual(unknown);
    }
    expect(sendCoachMessage).not.toHaveBeenCalled();
  });

  it("passes the trimmed message and key, and returns the API's reply", async () => {
    const reply = {
      conversation_id: null,
      stored: false,
      member_message: {},
      assistant_message: { proposal: null },
    };
    sendCoachMessage.mockResolvedValue({ ok: true, reply: reply as never, replayed: false });
    const result = await sendCoachMessageAction({
      key: KEY,
      message: "  What is on Monday?  ",
      conversationId: CONV,
    });
    expect(sendCoachMessage).toHaveBeenCalledWith(KEY, "What is on Monday?", CONV);
    expect(result).toEqual({ status: "reply", reply, replayed: false });
    expect(revalidatePath).not.toHaveBeenCalled(); // nothing stored, nothing to refresh
  });

  it("refreshes the plan page when a proposal was made", async () => {
    const reply = {
      conversation_id: CONV,
      stored: true,
      member_message: {},
      assistant_message: { proposal: { plan_id: CONV, version: 2, status: "proposed" } },
    };
    sendCoachMessage.mockResolvedValue({ ok: true, reply: reply as never, replayed: false });
    await sendCoachMessageAction({ key: KEY, message: "swap", conversationId: null });
    expect(revalidatePath).toHaveBeenCalledWith("/app/plan");
    expect(revalidatePath).toHaveBeenCalledWith("/app/assistant");
  });

  it("returns known failures as data and never invents a reply", async () => {
    sendCoachMessage.mockResolvedValue({ ok: false, code: "coach_busy", retryAfterS: 60 });
    expect(await sendCoachMessageAction({ key: KEY, message: "hi", conversationId: null })).toEqual(
      { status: "error", code: "coach_busy", retryAfterS: 60 },
    );
    sendCoachMessage.mockRejectedValue(new Error("boom"));
    expect(
      (await sendCoachMessageAction({ key: KEY, message: "hi", conversationId: null })).status,
    ).toBe("error");
  });

  it("lets a session-expired redirect through", async () => {
    sendCoachMessage.mockRejectedValue(new Error("REDIRECT /session-expired"));
    await expect(
      sendCoachMessageAction({ key: KEY, message: "hi", conversationId: null }),
    ).rejects.toThrow("REDIRECT");
  });
});

describe("consent and deletion", () => {
  it("grants the current consent version", async () => {
    grantChatConsent.mockResolvedValue({});
    expect(await grantChatConsentAction()).toEqual({ ok: true });
    expect(grantChatConsent).toHaveBeenCalledWith(1);
  });

  it("a conversation that isn't the member's is not reported as deleted", async () => {
    deleteConversation.mockResolvedValue(false);
    expect(await deleteConversationAction(CONV)).toEqual({ ok: false });
    expect(await deleteConversationAction("nope")).toEqual({ ok: false });
  });
});
