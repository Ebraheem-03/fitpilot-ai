// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { expectNoAxeViolations } from "@/lib/testing/axe";
import { PLAN_OLD, planResource } from "@/lib/testing/gym-fixtures";
import { TrainerChangeNotice } from "./TrainerChangeNotice";

afterEach(cleanup);

const changed = (reason: string | null) =>
  planResource({
    source: "trainer",
    reason,
    parent_plan_id: PLAN_OLD,
    changes: [
      {
        kind: "adjust",
        day_of_week: "monday",
        before: planResource().plan!.days[0]!.exercises[0]!,
        after: { ...planResource().plan!.days[0]!.exercises[0]!, sets: 2 },
      },
    ],
  });

describe("TrainerChangeNotice", () => {
  it("says the trainer changed the plan, with their reason", async () => {
    const { container } = render(<TrainerChangeNotice plan={changed("Shorter Mondays.")} />);
    expect(screen.getByTestId("trainer-change-notice").textContent).toBe(
      "Changed by your trainer: Shorter Mondays.",
    );
    await expectNoAxeViolations(container);
  });

  it("shows nothing for a version from any other source", () => {
    render(<TrainerChangeNotice plan={planResource()} />);
    expect(screen.queryByTestId("trainer-change-notice")).toBeNull();
  });
});
