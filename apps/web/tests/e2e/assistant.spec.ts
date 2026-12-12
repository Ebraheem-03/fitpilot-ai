// M4 S8 — FR-09: the coaching assistant (ADR-0014). Answers come from the member's saved plan
// (rule-based fake model, LLM_PROVIDER=fake in scripts/e2e.sh; CI never calls a live model).
// Without consent nothing is saved; health questions are referred with no training advice; a plan
// change is only a proposal the member accepts on the plan page; with consent the chat is saved,
// shows the proposal's status now, can be deleted, and another member can't open it.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { onboard, signUp } from "./helpers";

const visible = (page: Page, testId: string) => page.getByTestId(testId).filter({ visible: true });
const assistantMessages = (page: Page) =>
  page.locator('[data-testid="coach-message"][data-role="assistant"]').filter({ visible: true });

async function memberWithPlan(page: Page) {
  await signUp(page);
  await onboard(page);
  await page.goto("/app/plan");
  await page.getByRole("button", { name: "Generate my plan" }).filter({ visible: true }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
}

async function ask(page: Page, message: string) {
  const before = await assistantMessages(page).count();
  await page.getByLabel("Your message").filter({ visible: true }).fill(message);
  await page.getByRole("button", { name: "Send" }).filter({ visible: true }).click();
  await expect(assistantMessages(page)).toHaveCount(before + 1);
  return assistantMessages(page).last();
}

test("without consent: grounded answers, nothing saved, health questions referred", async ({
  page,
}) => {
  await memberWithPlan(page);
  await page.goto("/app");
  await page.getByRole("link", { name: "Ask the coach" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/app\/assistant$/);
  await expect(visible(page, "chat-consent")).toHaveAttribute("data-active", "false");

  const answer = await ask(page, "What is on Monday?");
  await expect(answer).toHaveAttribute("data-outcome", "answer");
  await expect(answer).toContainText("Monday");
  await expect(visible(page, "coach-unsaved")).toContainText("saving chats is off");

  const referral = await ask(page, "My knee hurts when I squat, what should I change?");
  await expect(referral).toHaveAttribute("data-outcome", "routed");
  await expect(referral).toContainText("physiotherapist");

  const results = await new AxeBuilder({ page }).include("main").analyze();
  expect(results.violations).toEqual([]);

  // nothing was saved: a reload starts empty and there are no saved chats
  await page.reload();
  await expect(visible(page, "coach-empty")).toBeVisible();
  await expect(page.getByTestId("coach-conversation")).toHaveCount(0);
});

test("a plan change is a proposal the member accepts; a saved chat is private and deletable", async ({
  page,
  browser,
}) => {
  await memberWithPlan(page);
  // an exercise of the plan's first day that has rep-based alternatives
  const target = await page
    .locator(
      '[data-testid="plan-view"] [data-testid="plan-exercise"]:not([data-exercise-id="plank"])',
    )
    .filter({ visible: true })
    .first()
    .getAttribute("data-exercise-id");
  expect(target).not.toBeNull();

  await page.goto("/app/assistant");
  await page.getByRole("button", { name: "Save my chats" }).filter({ visible: true }).click();
  await expect(visible(page, "chat-consent")).toHaveAttribute("data-active", "true");

  const reply = await ask(page, `Swap the ${target!.replaceAll("_", " ")} please`);
  await expect(reply).toHaveAttribute("data-outcome", "proposal");
  await expect(reply).toContainText("Your plan has not changed");
  await expect(reply.getByTestId("coach-proposal-status")).toHaveText("waiting for your decision");
  await expect(page).toHaveURL(/\/app\/assistant\?c=[0-9a-f-]{36}$/);
  const chatUrl = page.url();

  // the plan itself is unchanged until the member accepts the proposal
  await reply.getByRole("link", { name: "Review it and decide on your plan page" }).click();
  await expect(page).toHaveURL(/\/app\/plan/);
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  const pending = visible(page, "pending-proposal");
  await expect(pending).toHaveAttribute("data-plan-source", "assistant");
  await pending.getByRole("button", { name: "Accept this change" }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 2");

  // the saved chat survives a reload and shows the proposal's status now
  await page.goto(chatUrl);
  await expect(assistantMessages(page)).toHaveCount(1);
  await expect(visible(page, "coach-proposal-status")).toContainText("you accepted it");
  await expect(visible(page, "coach-conversation")).toHaveCount(1);

  // another member can't open it
  const other = await browser.newPage();
  await signUp(other);
  await onboard(other);
  await other.goto(chatUrl);
  await expect(visible(other, "coach-conversation-missing")).toBeVisible();
  await expect(other.getByTestId("coach-message")).toHaveCount(0);
  await other.close();

  // the member deletes it
  await visible(page, "coach-conversation")
    .getByRole("button", { name: /^Delete/ })
    .click();
  await expect(page.getByTestId("coach-conversation")).toHaveCount(0);
  await page.goto(chatUrl);
  await expect(visible(page, "coach-conversation-missing")).toBeVisible();
});
