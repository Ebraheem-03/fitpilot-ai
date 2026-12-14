// M5 S7 (FR-01): a member downloads everything we hold about them, then deletes their account;
// signing in again with the same (still existing) Supabase user reaches nothing.
import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { completeOnboarding, fillAuthForm, signUp } from "./helpers";

test("download my data, then delete my account", async ({ page }) => {
  const creds = await signUp(page);
  await completeOnboarding(page);

  const section = page.getByTestId("account-data");
  await expect(section).toBeVisible();
  const axe = await new AxeBuilder({ page }).include('[data-testid="account-data"]').analyze();
  expect(axe.violations).toEqual([]);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    section.getByRole("link", { name: "Download my data" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^fitpilot-data-\d{4}-\d{2}-\d{2}\.json$/);
  const data = JSON.parse(await readFile((await download.path())!, "utf8"));
  expect(data.format_version).toBe(1);
  expect(data.profile.primary_goal).toBe("strength");
  expect(JSON.stringify(data)).not.toContain(creds.email); // we never held the email

  await section.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Delete your account?" });
  const confirm = dialog.getByRole("button", { name: "Delete my account" });
  await dialog.getByLabel("Type DELETE").fill("delete");
  await expect(confirm).toBeDisabled();
  await dialog.getByLabel("Type DELETE").fill("DELETE");
  await confirm.click();
  await expect(page).toHaveURL(/\/sign-in$/);

  // the Supabase user still exists until the owner removes it; our API refuses it
  await fillAuthForm(page, creds);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/account-deleted$/);
  await expect(page.getByRole("heading", { name: "This account was deleted" })).toBeVisible();
});
