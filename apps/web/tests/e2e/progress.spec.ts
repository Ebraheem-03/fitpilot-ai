// M4 S6 — FR-10: the progress view and rule-based adjustments. A member completes the same plan
// day twice, recording every planned set → the progress view shows what was recorded → the rules
// suggest a change that cites both workouts → storing it makes a PROPOSAL (the plan is unchanged)
// → accepting it makes the next plan version. Another member sees none of it. Fake planner
// (LLM_PROVIDER=fake in scripts/e2e.sh); CI never calls a live model.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { signUp, startWorkout } from "./helpers";

const runner = (page: Page) => page.getByTestId("workout-runner").filter({ visible: true });
const visible = (page: Page, testId: string) => page.getByTestId(testId).filter({ visible: true });

// Words that would claim a change in the body; progress copy must never use them (FR-10).
const CLAIMS =
  /\b(stronger|strength|fitter|fitness|muscles?|fat|weight|leaner|gains?|gained|improv\w*|results?|transform\w*|burn\w*|tone[ds]?)\b/i;

/** Log every set of every exercise by hand, at exactly the plan's target (the form's default). */
async function recordEverySet(page: Page) {
  const r = runner(page);
  for (let guard = 0; guard < 80; guard++) {
    const phase = await r.getAttribute("data-phase");
    if (phase === "finish") return;
    if (phase === "rest") {
      await r.getByRole("button", { name: "Skip rest" }).click();
      continue;
    }
    const id = await r.getAttribute("data-current-exercise");
    const setNumber = await r.getAttribute("data-set-number");
    const byCamera = r.getByRole("button", { name: "Log this set by hand instead" });
    if (await byCamera.isVisible()) await byCamera.click();
    await r.getByRole("button", { name: "Save set", exact: true }).click();
    await page.waitForFunction(
      ([prev, n]) => {
        const el = document.querySelector('[data-testid="workout-runner"]:not([hidden])');
        return (
          el?.getAttribute("data-phase") !== "set" ||
          el.getAttribute("data-current-exercise") !== prev ||
          el.getAttribute("data-set-number") !== n
        );
      },
      [id, setNumber],
    );
  }
  throw new Error("the workout did not finish");
}

async function completeWorkout(page: Page) {
  await runner(page).getByRole("button", { name: "Complete workout" }).click();
  await expect(page).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}\/summary$/);
}

async function twoFullMondays(page: Page) {
  await signUp(page);
  await startWorkout(page);
  await expect(runner(page)).toBeVisible();
  await recordEverySet(page);
  await completeWorkout(page);

  await page.goto("/app/plan");
  await page.getByRole("button", { name: "Start Monday's workout", exact: true }).click();
  await expect(page).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}$/);
  await expect(runner(page)).toBeVisible();
  await recordEverySet(page);
  await completeWorkout(page);
}

test("EXIT-S6: two full workouts → progress view → a suggestion citing both → proposal → accept", async ({
  page,
}) => {
  await twoFullMondays(page);

  await page.goto("/app/progress");
  await expect(page.getByRole("heading", { level: 1, name: "Your progress" })).toBeVisible();
  // the view reports what was recorded
  await expect(visible(page, "stat-completed")).toHaveText("2");
  await expect(visible(page, "stat-active-days")).toHaveText("1");
  await expect(visible(page, "week-row").last()).toContainText("2 workouts");
  const exercises = visible(page, "exercise-progress");
  expect(await exercises.count()).toBeGreaterThan(0);
  await expect(exercises.first().getByTestId("exercise-totals")).toContainText(
    "Recorded in 2 workouts",
  );
  await expect(visible(page, "recorded-only-note")).toContainText(
    "only describe what you recorded",
  );

  // the rules suggest a change, citing the two workouts they used
  const suggestions = visible(page, "suggestion");
  expect(await suggestions.count()).toBeGreaterThan(0);
  const first = suggestions.first();
  await expect(first).toHaveAttribute("data-rule-id", "progress.two_full_sessions");
  await expect(first.getByTestId("cited-session")).toHaveCount(2);
  const summary = await first.getByTestId("suggestion-summary").innerText();
  expect(summary).toMatch(/recorded all/);
  expect(summary).not.toMatch(CLAIMS);
  const change = await first.getByTestId("suggestion-change").innerText(); // "3 × 10 reps → 3 × 11 reps"
  expect(change).toMatch(/^\d+ × \d+ (reps|s) → \d+ × \d+ (reps|s)$/);
  // it is only a suggestion: nothing to accept until it is stored as a proposal
  await expect(page.getByRole("button", { name: "Accept this change" })).toHaveCount(0);

  const { violations } = await new AxeBuilder({ page }).include("body").analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, serious.map((v) => v.id).join(", ")).toEqual([]);

  // store it: a proposal, not their plan
  await page.getByRole("button", { name: "Review these changes" }).click();
  await expect(visible(page, "propose-done")).toContainText("Your plan is unchanged");
  const pending = visible(page, "pending-proposal");
  await expect(pending).toHaveCount(1);
  await expect(pending).toHaveAttribute("data-plan-source", "adjustment_rule");
  await expect(pending.getByTestId("proposal-reason")).toContainText("recorded workouts");
  await expect(visible(page, "pending-adjustments").getByTestId("cited-session")).not.toHaveCount(
    0,
  );
  await expect(page.getByRole("button", { name: "Review these changes" })).toBeDisabled();

  await page.goto("/app/plan");
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");

  // accept it from the progress page: the next version is the member's plan
  await page.goto("/app/progress");
  await visible(page, "pending-proposal")
    .getByRole("button", { name: "Accept this change" })
    .click();
  // the page refreshes and the decided proposal leaves the list (as on the plan page)
  await expect(visible(page, "pending-proposal")).toHaveCount(0);
  await page.goto("/app/plan");
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 2");

  // the evidence starts again with the new version: nothing is suggested from the old workouts
  await page.goto("/app/progress");
  await expect(visible(page, "no-suggestions")).toBeVisible();
  await expect(visible(page, "stat-completed")).toHaveText("2");
});

test("another member sees none of it and has nothing suggested", async ({ browser, page }) => {
  await twoFullMondays(page);

  const other = await browser.newPage();
  await signUp(other);
  await other.goto("/app/progress");
  await expect(visible(other, "no-sessions")).toBeVisible();
  await expect(visible(other, "no-exercises")).toBeVisible();
  await expect(visible(other, "no-suggestions")).toBeVisible();
  await expect(visible(other, "suggestion")).toHaveCount(0);
  await other.close();
});
