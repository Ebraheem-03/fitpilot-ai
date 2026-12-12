import { describe, expect, it } from "vitest";
import {
  CHAT_CONSENT_VERSION,
  ChatConsentGrant,
  CoachConversation,
  CoachMessage,
  CoachMessageRequest,
  CoachReply,
} from "../src";

const ok = (schema: { safeParse: (v: unknown) => { success: boolean } }, value: unknown) =>
  schema.safeParse(value).success;

const NOW = "2026-12-12T10:00:00+00:00";
const ID = "8f8e0a52-61c3-4c3f-9a4e-3c1f6f7a1b2c";

const member = () => ({
  id: ID,
  role: "member",
  content: "What is on Monday?",
  created_at: NOW,
  outcome: null,
  cited_cues: [],
  proposal: null,
  proposal_error: null,
});
const assistant = () => ({
  ...member(),
  role: "assistant",
  content: "Monday is a full-body day: Bodyweight Squat, Glute Bridge and Plank.",
  outcome: "answer",
});

describe("CoachMessageRequest (FR-09)", () => {
  it("accepts a message, with or without a conversation", () => {
    expect(ok(CoachMessageRequest, { message: "Hi" })).toBe(true);
    expect(CoachMessageRequest.parse({ message: "Hi" }).conversation_id).toBeNull();
    expect(ok(CoachMessageRequest, { message: "Hi", conversation_id: ID })).toBe(true);
  });

  it("refuses empty, overlong and unknown fields", () => {
    expect(ok(CoachMessageRequest, { message: "   " })).toBe(false);
    expect(ok(CoachMessageRequest, { message: "x".repeat(1001) })).toBe(false);
    expect(ok(CoachMessageRequest, { message: "Hi", user_id: ID })).toBe(false);
  });
});

describe("ChatConsentGrant (ADR-0014)", () => {
  it("accepts only versions the API knows", () => {
    expect(ok(ChatConsentGrant, { version: CHAT_CONSENT_VERSION })).toBe(true);
    expect(ok(ChatConsentGrant, { version: 0 })).toBe(false);
    expect(ok(ChatConsentGrant, { version: CHAT_CONSENT_VERSION + 1 })).toBe(false);
  });
});

describe("CoachMessage (FR-09)", () => {
  it("accepts a member message and an assistant answer", () => {
    expect(ok(CoachMessage, member())).toBe(true);
    expect(ok(CoachMessage, assistant())).toBe(true);
  });

  it("needs an outcome exactly on assistant messages", () => {
    expect(ok(CoachMessage, { ...member(), outcome: "answer" })).toBe(false);
    expect(ok(CoachMessage, { ...assistant(), outcome: null })).toBe(false);
  });

  it("carries a proposal only on a proposal outcome, and an error only when none was made", () => {
    const proposal = { plan_id: ID, version: 2, status: "proposed" };
    expect(ok(CoachMessage, { ...assistant(), outcome: "proposal", proposal })).toBe(true);
    expect(ok(CoachMessage, { ...assistant(), outcome: "answer", proposal })).toBe(false);
    expect(ok(CoachMessage, { ...assistant(), outcome: "proposal" })).toBe(false);
    const error = { code: "proposal_pending", issues: [] };
    expect(
      ok(CoachMessage, { ...assistant(), outcome: "proposal_not_made", proposal_error: error }),
    ).toBe(true);
    expect(ok(CoachMessage, { ...assistant(), proposal_error: error })).toBe(false);
  });

  it("has a refusal code for a proposal the backend could not make for any other reason", () => {
    const error = { code: "proposal_failed", issues: [] };
    expect(
      ok(CoachMessage, { ...assistant(), outcome: "proposal_not_made", proposal_error: error }),
    ).toBe(true);
  });

  it("cites cues by rule and message id with recorded measurements", () => {
    const cue = {
      rule_id: "squat.depth.shallow",
      message_id: "squat_depth_shallow_v1",
      exercise_id: "bodyweight_squat",
      session_id: ID,
      times_shown: 2,
      last_measurements: { min_knee_angle_deg: 131 },
    };
    expect(ok(CoachMessage, { ...assistant(), cited_cues: [cue] })).toBe(true);
    expect(ok(CoachMessage, { ...assistant(), cited_cues: [{ ...cue, rule_id: "Deeper!" }] })).toBe(
      false,
    );
    expect(ok(CoachMessage, { ...member(), cited_cues: [cue] })).toBe(false);
  });
});

describe("CoachReply and CoachConversation (FR-09)", () => {
  it("a reply that was not stored has no ids", () => {
    const reply = {
      conversation_id: null,
      stored: false,
      member_message: { ...member(), id: null },
      assistant_message: { ...assistant(), id: null },
    };
    expect(ok(CoachReply, reply)).toBe(true);
    expect(ok(CoachReply, { ...reply, conversation_id: ID })).toBe(false);
    expect(ok(CoachReply, { ...reply, member_message: member() })).toBe(false);
  });

  it("a stored reply has ids", () => {
    const reply = {
      conversation_id: ID,
      stored: true,
      member_message: member(),
      assistant_message: assistant(),
    };
    expect(ok(CoachReply, reply)).toBe(true);
    expect(ok(CoachReply, { ...reply, assistant_message: { ...assistant(), id: null } })).toBe(
      false,
    );
  });

  it("a conversation lists stored messages", () => {
    const conversation = {
      id: ID,
      created_at: NOW,
      updated_at: NOW,
      messages: [member(), assistant()],
    };
    expect(ok(CoachConversation, conversation)).toBe(true);
    expect(ok(CoachConversation, { ...conversation, messages: [{ ...member(), id: null }] })).toBe(
      false,
    );
  });
});
