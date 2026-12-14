import { describe, expect, it } from "vitest";
import * as fx from "./gym-fixtures";

describe("gym fixtures", () => {
  it("are all valid contract shapes", () => {
    for (const make of [
      fx.myGym,
      fx.memberEscalation,
      fx.memberRow,
      fx.trainerRow,
      fx.analytics,
      fx.auditEvent,
      fx.trainerMember,
      fx.escalation,
      fx.planResource,
      fx.trainerDetail,
    ]) {
      expect(() => make()).not.toThrow();
    }
  });
});
