// M4 S7 — FR-08: set food preferences, get a meal plan from the rule-based fake planner
// (LLM_PROVIDER=fake in scripts/e2e.sh; CI never calls a live model), see meals with portions and
// timing, the grocery list and the assumptions; screening refers instead of planning; another
// member sees none of it.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { field, signUp } from "./helpers";

const visible = (page: Page, testId: string) => page.getByTestId(testId).filter({ visible: true });
const makePlan = (page: Page) =>
  page
    .getByRole("button", { name: /Make my meal plan|Make a new meal plan/ })
    .filter({ visible: true });

async function savePreferences(page: Page) {
  await page.goto("/app/nutrition");
  await expect(visible(page, "not-medical-advice")).toBeVisible();
  await expect(visible(page, "no-preferences")).toBeVisible();
  await field(page, "How you eat").selectOption("vegetarian");
  await page.getByRole("checkbox", { name: "Peanuts" }).filter({ visible: true }).check();
  await page.getByRole("radio", { name: "Tight" }).filter({ visible: true }).check();
  await field(page, "Meals per day").fill("3");
  await page.getByRole("button", { name: "Save preferences" }).filter({ visible: true }).click();
  await expect(visible(page, "preferences-status")).toHaveText("Preferences saved.");
  await expect(makePlan(page)).toBeVisible();
}

test("preferences → meal plan with portions, timing, grocery list and assumptions", async ({
  page,
}) => {
  await signUp(page);
  await savePreferences(page);
  await makePlan(page).click();

  await expect(visible(page, "meal-generate-done")).toContainText("version 1");
  const plan = visible(page, "meal-plan");
  await expect(plan).toBeVisible();
  await expect(plan.getByTestId("meal-day")).toHaveCount(7);
  await expect(plan.getByTestId("meal")).toHaveCount(21);
  await expect(plan.getByTestId("meal-time").first()).toHaveText(/^\d{2}:\d{2}$/);
  // estimates are ranges, never single values
  await expect(plan.getByTestId("meal-energy").first()).toHaveText(/^about [\d,]+–[\d,]+ kcal/);
  await plan.getByText("Ingredients and steps").first().click();
  await expect(plan.getByTestId("meal-portions").first()).toContainText(/\d+(\.5)? g /);
  expect(await plan.getByTestId("grocery-item").count()).toBeGreaterThan(5);
  await expect(plan.getByTestId("plan-assumptions")).toContainText("peanuts were left out");
  await expect(plan.getByTestId("plan-assumptions")).toContainText("not medical or dietary advice");
  // no peanut recipe for a member who said they are allergic
  await expect(plan.getByTestId("meal").filter({ hasText: /peanut/i })).toHaveCount(0);
  await expect(plan.getByTestId("grocery-item").filter({ hasText: /peanut/i })).toHaveCount(0);

  await page.reload();
  await expect(visible(page, "meal-plan")).toBeVisible();
  await expect(visible(page, "meal-plan-version")).toHaveText("· version 1");
  await expect(
    page.getByRole("checkbox", { name: "Peanuts" }).filter({ visible: true }),
  ).toBeChecked();
});

test("a screening answer refers to a professional instead of making a plan", async ({ page }) => {
  await signUp(page);
  await savePreferences(page);
  await page
    .getByRole("checkbox", { name: "I have or have had an eating disorder" })
    .filter({ visible: true })
    .check();
  await makePlan(page).click();
  const referral = visible(page, "meal-referral");
  await expect(referral).toContainText("Please talk to a qualified professional");
  await expect(referral).toContainText("answers were not saved");
  await expect(page.getByTestId("meal-plan")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("meal-plan")).toHaveCount(0);
});

test("another member sees none of my preferences or meal plan", async ({ browser }) => {
  const a = await browser.newPage();
  await signUp(a);
  await savePreferences(a);
  await makePlan(a).click();
  await expect(visible(a, "meal-plan")).toBeVisible();

  const b = await browser.newPage();
  await signUp(b);
  await b.goto("/app/nutrition");
  await expect(visible(b, "no-preferences")).toBeVisible();
  await expect(b.getByTestId("meal-plan")).toHaveCount(0);
  await expect(
    b.getByRole("checkbox", { name: "Peanuts" }).filter({ visible: true }),
  ).not.toBeChecked();
});

test("nutrition page is keyboard operable, has no serious a11y issues and fits a phone", async ({
  page,
}) => {
  await signUp(page);
  await savePreferences(page);
  const button = makePlan(page);
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(visible(page, "meal-plan")).toBeVisible();

  const { violations } = await new AxeBuilder({ page }).include("body").analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, serious.map((v) => v.id).join(", ")).toEqual([]);

  await page.setViewportSize({ width: 375, height: 740 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    )
    .toBeLessThanOrEqual(0);
});

test("M5 S7: a member can delete saved food preferences, allergies included", async ({ page }) => {
  await signUp(page);
  await savePreferences(page);
  const del = visible(page, "delete-preferences");
  await del.getByRole("button", { name: "Delete my food preferences" }).click();
  await del.getByRole("alertdialog").getByRole("button", { name: "Delete", exact: true }).click();
  await expect(visible(page, "no-preferences")).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: "Peanuts" }).filter({ visible: true }),
  ).not.toBeChecked();
  await page.reload();
  await expect(visible(page, "no-preferences")).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: "Peanuts" }).filter({ visible: true }),
  ).not.toBeChecked();
});
