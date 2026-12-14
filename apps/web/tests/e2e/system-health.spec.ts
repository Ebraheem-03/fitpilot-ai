// M5 S6 (FR-13): the platform admin's system-health page reports readiness from the running API;
// anyone else gets "not found", on the page and at the API.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { apiGet, grantPlatformAdmin, signUpAccount } from "./accounts";

test("a platform admin sees the system ready; a member gets not found", async ({
  browser,
  request,
}) => {
  const admin = await (await browser.newContext()).newPage();
  const platform = await signUpAccount(admin, request);
  grantPlatformAdmin(platform.userId);

  await admin.goto("/app/admin");
  await admin.getByRole("link", { name: "System health" }).click();
  await expect(admin).toHaveURL(/\/app\/admin\/system$/);
  await expect(admin.getByRole("heading", { level: 1, name: "System health" })).toBeVisible();
  await expect(admin.getByTestId("readiness").filter({ visible: true })).toHaveText("Ready");
  const { violations } = await new AxeBuilder({ page: admin }).include("body").analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, serious.map((v) => v.id).join(", ")).toEqual([]);
  expect((await apiGet(request, platform, "/admin/system-health")).status()).toBe(200);

  const member = await (await browser.newContext()).newPage();
  const someone = await signUpAccount(member, request);
  await member.goto("/app/admin/system");
  await expect(member.getByText("This page could not be found.")).toBeVisible();
  await expect(member.getByTestId("readiness")).toHaveCount(0);
  expect((await apiGet(request, someone, "/admin/system-health")).status()).toBe(404);

  await admin.context().close();
  await member.context().close();
});
