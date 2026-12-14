import { describe, expect, it } from "vitest";
import { GYM, MEMBER, memberEscalation } from "@/lib/testing/gym-fixtures";
import { openRequest } from "./open-request";

describe("openRequest", () => {
  it("is the member's own unresolved request in this gym, never the trainer's or a resolved one", () => {
    const resolved = memberEscalation({ status: "resolved" });
    const trainers = memberEscalation({ source: "trainer" });
    const elsewhere = memberEscalation({ gym_id: MEMBER });
    expect(openRequest([resolved, trainers, elsewhere], GYM)).toBeNull();
    const open = memberEscalation({ status: "acknowledged" });
    expect(openRequest([resolved, open], GYM)).toBe(open);
  });
});
