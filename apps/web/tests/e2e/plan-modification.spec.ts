// M4 S5 — FR-02, FR-10: controlled plan modification. A member changes one exercise (adjust or
// swap) → the server validates → the change is a PROPOSAL, not their plan → they accept or
// decline → versions and what changed stay in the history. Fake planner (LLM_PROVIDER=fake in
// scripts/e2e.sh); CI never calls a live model.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { onboard, signUp } from "./helpers";

const planView = (page: Page) => page.getByTestId("plan-view").filter({ visible: true });
const firstMondayExercise = (page: Page) =>
  planView(page).getByTestId("plan-day-monday").getByTestId("plan-exercise").first();
const pending = (page: Page) => page.getByTestId("pending-proposal").filter({ visible: true });
const versions = (page: Page) => page.getByTestId("plan-version").filter({ visible: true });

async function planWithOneVersion(page: Page) {
  await signUp(page);
  await onboard(page);
  await page.goto("/app/plan");
  await page.getByRole("button", { name: "Generate my plan" }).filter({ visible: true }).click();
  await expect(planView(page)).toBeVisible();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
}

async function openChangeForm(page: Page) {
  const exercise = firstMondayExercise(page);
  await exercise.getByRole("button", { name: /^Change this exercise/ }).click();
  return exercise.getByTestId("change-form");
}

test("adjust an exercise: it is a proposal until accepted, then a new version with its history", async ({
  page,
}) => {
  await planWithOneVersion(page);
  const exercise = firstMondayExercise(page);
  const before = await exercise.getByTestId("plan-prescription").innerText(); // "3 × 10 reps"
  const sets = Number(before.split(" ")[0]);
  const newSets = sets > 1 ? sets - 1 : sets + 1;

  const form = await openChangeForm(page);
  await form.getByLabel("Sets", { exact: true }).fill(String(newSets));
  await form.getByLabel("Why? (optional)").fill("Trying a different volume");
  await form.getByRole("button", { name: "Review the change" }).click();
  await expect(form.getByTestId("change-proposed")).toContainText("waiting for your decision");

  // stored, listed with its source, reason and change: but NOT the member's plan yet
  await expect(pending(page)).toHaveCount(1);
  await expect(pending(page)).toHaveAttribute("data-plan-source", "member_modification");
  await expect(pending(page).getByTestId("proposal-reason")).toContainText(
    "Trying a different volume",
  );
  await expect(pending(page).getByTestId("change-summary")).toContainText(
    `${before} → ${newSets} ×`,
  );
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  await expect(exercise.getByTestId("plan-prescription")).toHaveText(before);
  // a second change waits until this one is decided (the first row's own form is open)
  await expect(
    planView(page)
      .getByRole("button", { name: /^Change this exercise/ })
      .first(),
  ).toBeDisabled();

  await pending(page).getByRole("button", { name: "Accept this change" }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 2");
  await expect(pending(page)).toHaveCount(0);
  await expect(firstMondayExercise(page).getByTestId("plan-prescription")).toHaveText(
    new RegExp(`^${newSets} × `),
  );

  // history: version 2 is current and says what it changed; version 1 is kept as it was
  await expect(versions(page)).toHaveCount(2);
  await expect(versions(page).nth(0)).toHaveAttribute("data-plan-status", "active");
  await expect(versions(page).nth(0)).toHaveAttribute("data-plan-source", "member_modification");
  await expect(versions(page).nth(0).getByTestId("change-summary")).toContainText(`${sets} × `);
  await expect(versions(page).nth(1)).toHaveAttribute("data-plan-status", "superseded");
  await versions(page).nth(1).getByRole("link").click();
  await expect(page.getByRole("heading", { level: 1, name: "Plan version 1" })).toBeVisible();
  await expect(
    page
      .getByTestId("plan-view")
      .filter({ visible: true })
      .getByTestId("plan-day-monday")
      .getByTestId("plan-exercise")
      .first()
      .getByTestId("plan-prescription"),
  ).toHaveText(before);
});

test("a change that breaks a rule is refused with the reasons and nothing is saved", async ({
  page,
}) => {
  await planWithOneVersion(page);
  const form = await openChangeForm(page);
  // six sets with four minutes of rest cannot fit in a 45-minute session
  await form.getByLabel("Sets", { exact: true }).fill("6");
  await form.getByLabel("Rest between sets (s)").fill("240");
  await form.getByRole("button", { name: "Review the change" }).click();

  await expect(form.getByTestId("change-error-invalid")).toContainText("nothing was saved");
  await expect(form.getByTestId("change-issues")).toContainText("longer than the time you have");
  await expect(pending(page)).toHaveCount(0);
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  await expect(versions(page)).toHaveCount(1);
});

test("swap an exercise and decline: the plan stays as it was and the declined change is in the history", async ({
  page,
}) => {
  await planWithOneVersion(page);
  const exercise = firstMondayExercise(page);
  const nameBefore = await exercise.locator("span.font-medium").first().innerText();

  const form = await openChangeForm(page);
  await form.getByRole("radio", { name: "Swap for another exercise" }).check();
  await form.getByLabel("New exercise").selectOption({ index: 1 });
  await form.getByRole("button", { name: "Review the change" }).click();
  await expect(form.getByTestId("change-proposed")).toBeVisible();
  await expect(pending(page).getByTestId("change-summary")).toContainText(`${nameBefore} →`);

  await pending(page).getByRole("button", { name: "Decline" }).click();
  await expect(pending(page)).toHaveCount(0);
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  await expect(firstMondayExercise(page).locator("span.font-medium").first()).toHaveText(
    nameBefore,
  );
  await expect(versions(page)).toHaveCount(2);
  await expect(versions(page).nth(0)).toHaveAttribute("data-plan-status", "declined");
  await expect(versions(page).nth(1)).toHaveAttribute("data-plan-status", "active");
});

test("swap an exercise and accept it", async ({ page }) => {
  await planWithOneVersion(page);
  const form = await openChangeForm(page);
  await form.getByRole("radio", { name: "Swap for another exercise" }).check();
  const choice = form.getByLabel("New exercise");
  await choice.selectOption({ index: 1 });
  const nameAfter = await choice.locator("option:checked").innerText();
  await form.getByRole("button", { name: "Review the change" }).click();
  await expect(pending(page)).toHaveCount(1);
  await pending(page).getByRole("button", { name: "Accept this change" }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 2");
  await expect(firstMondayExercise(page).locator("span.font-medium").first()).toHaveText(nameAfter);
});

test("a pending change is private, keyboard operable and passes the accessibility scan", async ({
  browser,
}) => {
  const a = await (await browser.newContext()).newPage();
  await planWithOneVersion(a);
  const form = await openChangeForm(a);
  await form.getByLabel("Sets", { exact: true }).fill("2");
  await form.getByRole("button", { name: "Review the change" }).click();
  await expect(pending(a)).toHaveCount(1);

  const { violations } = await new AxeBuilder({ page: a }).include("body").analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, serious.map((v) => v.id).join(", ")).toEqual([]);

  // keyboard: the decision buttons are reachable
  const accept = pending(a).getByRole("button", { name: "Accept this change" });
  await accept.focus();
  await expect(accept).toBeFocused();

  // another member cannot open my proposed version
  await versions(a).nth(0).getByRole("link").click();
  await expect(a).toHaveURL(/\/app\/plan\/[0-9a-f-]{36}$/);
  await expect(a.getByTestId("plan-status")).toContainText("Waiting for your decision");
  const url = a.url();
  const b = await (await browser.newContext()).newPage();
  await signUp(b);
  await b.goto(url);
  await expect(b.getByText("This page could not be found.")).toBeVisible();

  await a.goto("/app/plan");
  await expect(pending(a)).toHaveCount(1);
  await a.setViewportSize({ width: 375, height: 740 });
  await expect
    .poll(() =>
      a.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
    )
    .toBeLessThanOrEqual(0);
});
