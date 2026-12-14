// M5 EXIT (blueprint §11, the gym half; deployment is proven separately): "an administrator can
// manage the demo gym, a trainer can review assigned members". FR-11, FR-01, FR-06.
//
// One journey through the real UI with six people: a platform admin (granted by the same script
// the owner runs, since that role has no UI by design), a gym admin, trainers A and B, members 1
// and 2. Every step is asserted on screen; the API is only used for setup that has no UI (user ids,
// the platform-admin grant) and to prove denials are 404 at the API as well as on the page.
// Fake planner (LLM_PROVIDER=fake in scripts/e2e.sh).
import { randomBytes } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { apiGet, grantPlatformAdmin, signUpAccount, type Account } from "./accounts";
import { onboard } from "./helpers";

const NOT_FOUND = "This page could not be found.";
const visible = (page: Page, testId: string) => page.getByTestId(testId).filter({ visible: true });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).filter({ visible: true });

async function newPage(browser: Browser) {
  return (await browser.newContext()).newPage();
}

async function expectNoSeriousA11yIssues(page: Page, where: string) {
  const { violations } = await new AxeBuilder({ page }).include("body").analyze();
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious, `${where}: ${serious.map((v) => v.id).join(", ")}`).toEqual([]);
}

async function expectNotFound(page: Page, url: string) {
  await page.goto(url);
  await expect(page.getByText(NOT_FOUND), `${url} should be not found`).toBeVisible();
}

/** Join a gym by code through the member's gym page, with the sharing consent ticked. */
async function joinGym(page: Page, joinCode: string, displayName: string, gymName: string) {
  await page.goto("/app/gym");
  const form = visible(page, "join-gym-form");
  await form.getByLabel("Join code").fill(joinCode);
  await form.getByLabel("Your name at this gym").fill(displayName);
  await form
    .getByRole("checkbox", { name: "I agree that this gym's trainers can see my training" })
    .check();
  await form.getByRole("button", { name: "Join gym" }).click();
  const card = visible(page, "my-gym");
  await expect(card.getByRole("heading", { name: gymName })).toBeVisible();
  await expect(card.getByTestId("my-gym-your-name-here")).toHaveText(displayName);
  await expect(card.getByTestId("my-gym-membership")).toHaveText("Active");
}

/** A member row of the gym admin's table, found by the name in its row header. */
const memberRow = (page: Page, name: string) =>
  visible(page, "gym-member-row").filter({
    has: page.getByRole("rowheader", { name, exact: true }),
  });

/** Open the "Manage" panel of one row (closing any other) and return it. */
async function manage(page: Page, name: string) {
  const toggle = page.getByRole("button", { name: `Manage ${name}`, exact: true });
  if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
  const panel = page.getByRole("group", { name: `Manage ${name}`, exact: true });
  await expect(panel).toBeVisible();
  return panel;
}

const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1280, height: 720 };

async function expectNoHorizontalScroll(page: Page, where: string) {
  await expect
    .poll(
      () =>
        page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ),
      { message: `${where}: the page scrolls sideways` },
    )
    .toBeLessThanOrEqual(0);
}

const audit = (page: Page, action: string) =>
  visible(page, "audit-event").and(page.locator(`[data-action="${action}"]`));

test("EXIT: an administrator manages the demo gym, a trainer reviews assigned members", async ({
  browser,
  request,
}) => {
  test.setTimeout(300_000);
  expect(process.env.LLM_PROVIDER, "e2e must run the fake LLM provider").toBe("fake");
  const run = randomBytes(3).toString("hex");
  const gymName = `FitPilot Demo Gym ${run}`;
  const names = { a: "Trainer A", b: "Trainer B", m1: "Member 1", m2: "Member 2" };

  const platform = await newPage(browser);
  const admin = await newPage(browser);
  const trainerA = await newPage(browser);
  const trainerB = await newPage(browser);
  const member1 = await newPage(browser);
  const member2 = await newPage(browser);
  const who = {} as Record<"platform" | "admin" | "a" | "b" | "m1" | "m2", Account>;
  let joinCode = "";
  let gymId = "";
  const planReason = `Fewer sets while the technique settles (${run})`;
  const askNote = `Is my knee position right on the squat? (${run})`;
  const answer = `Push the knees out over the toes; film one set for me (${run})`;

  await test.step("setup: six accounts; the platform admin is granted by the owner's script", async () => {
    who.platform = await signUpAccount(platform, request);
    who.admin = await signUpAccount(admin, request);
    who.a = await signUpAccount(trainerA, request);
    who.b = await signUpAccount(trainerB, request);
    who.m1 = await signUpAccount(member1, request);
    who.m2 = await signUpAccount(member2, request);
    grantPlatformAdmin(who.platform.userId);
  });

  await test.step("platform admin creates the gym and appoints its admin in the UI", async () => {
    await platform.goto("/app/admin");
    await expect(platform.getByRole("heading", { level: 1, name: "Admin" })).toBeVisible();
    await platform.getByLabel("Gym name", { exact: true }).fill(gymName);
    await button(platform, "Create gym").click();
    await expect(platform.getByText(`Created ${gymName}.`)).toBeVisible();
    const gymSelect = platform.getByLabel("Gym", { exact: true });
    await expect(gymSelect.locator("option", { hasText: gymName })).toHaveCount(1);
    await gymSelect.selectOption({ label: gymName });
    await platform.getByLabel("User id", { exact: true }).fill(who.admin.userId);
    await button(platform, "Appoint gym admin").click();
    await expect(platform.getByText("Gym admin appointed.")).toBeVisible();
    await expectNoSeriousA11yIssues(platform, "platform admin page");
  });

  await test.step("gym admin sees their gym and its join code", async () => {
    await admin.goto("/app/admin");
    await expect(admin.getByRole("heading", { level: 1, name: gymName })).toBeVisible();
    await expect(
      admin.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Gym admin" }),
    ).toBeVisible();
    joinCode = (await visible(admin, "join-code").innerText()).trim();
    expect(joinCode, "join code is 10 letters and numbers").toMatch(/^[A-Z0-9]{10}$/);
    const gyms = await apiGet(request, who.admin, "/admin/gyms");
    expect(gyms.status()).toBe(200);
    gymId = ((await gyms.json()) as { gyms: { id: string; name: string }[] }).gyms.find(
      (g) => g.name === gymName,
    )!.id;
    expect(gymId).toBeTruthy();
  });

  await test.step("trainers A and B join by code; the admin makes them trainers", async () => {
    await joinGym(trainerA, joinCode, names.a, gymName);
    await joinGym(trainerB, joinCode, names.b, gymName);
    await admin.goto("/app/admin");
    for (const name of [names.a, names.b]) {
      await expect(memberRow(admin, name)).toBeVisible();
      const panel = await manage(admin, name);
      await panel.getByRole("button", { name: "Make trainer", exact: true }).click();
      await panel.getByRole("button", { name: `Yes, make ${name} a trainer` }).click();
      await expect(panel.getByRole("status")).toHaveText(`${name} is now a trainer.`);
      await expect(memberRow(admin, name).getByRole("cell").nth(0)).toHaveText("Trainer");
    }
  });

  await test.step("members 1 and 2 onboard, get a plan and join by code with consent", async () => {
    for (const [page, name] of [
      [member1, names.m1],
      [member2, names.m2],
    ] as const) {
      await onboard(page);
      await page.goto("/app/plan");
      await button(page, "Generate my plan").click();
      await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
      await joinGym(page, joinCode, name, gymName);
      await expect(visible(page, "my-gym-your-trainer")).toHaveText("No trainer assigned yet");
    }
  });

  await test.step("gym admin: both members listed with status; assign trainer A; pause member 2", async () => {
    await admin.goto("/app/admin");
    for (const name of [names.m1, names.m2]) {
      const cells = memberRow(admin, name).getByRole("cell");
      await expect(cells.nth(0)).toHaveText("Member");
      await expect(cells.nth(1)).toHaveText("Active");
      await expect(cells.nth(2)).toHaveText("None");
    }

    // trainer A gets both members, then member 2 is paused: paused members are hidden from
    // their trainer while the assignment stays (ADR-0016)
    // member 1 at phone width, with the keyboard only: Enter opens the panel, the trainer is
    // chosen with the arrow keys, Tab reaches "Assign trainer" and Enter presses it
    await admin.setViewportSize(PHONE);
    await expectNoHorizontalScroll(admin, "gym admin page at phone width");
    const toggle = admin.getByRole("button", { name: `Manage ${names.m1}`, exact: true });
    await toggle.focus();
    await admin.keyboard.press("Enter");
    const m1Panel = admin.getByRole("group", { name: `Manage ${names.m1}`, exact: true });
    await expect(m1Panel).toBeVisible();
    const trainerSelect = m1Panel.getByLabel("Trainer", { exact: true });
    await trainerSelect.focus();
    await expect(trainerSelect).toBeFocused();
    for (let i = 0; i < 3 && (await trainerSelect.inputValue()) !== who.a.userId; i++) {
      await admin.keyboard.press("ArrowDown");
    }
    await expect(trainerSelect).toHaveValue(who.a.userId);
    await admin.keyboard.press("Tab");
    const assign = m1Panel.getByRole("button", { name: "Assign trainer", exact: true });
    await expect(assign).toBeFocused();
    await admin.keyboard.press("Enter");
    await expect(m1Panel.getByRole("status")).toHaveText("Trainer assigned.");
    await expect(memberRow(admin, names.m1).getByRole("cell").nth(2)).toHaveText(names.a);
    await expectNoHorizontalScroll(admin, "gym admin page with a member panel open at phone width");
    await admin.setViewportSize(DESKTOP);

    const m2Panel = await manage(admin, names.m2);
    await m2Panel.getByLabel("Trainer", { exact: true }).selectOption({ label: names.a });
    await m2Panel.getByRole("button", { name: "Assign trainer", exact: true }).click();
    await expect(m2Panel.getByRole("status")).toHaveText("Trainer assigned.");
    await expect(memberRow(admin, names.m2).getByRole("cell").nth(2)).toHaveText(names.a);
    const panel = await manage(admin, names.m2);
    await panel.getByLabel("Membership status").selectOption({ label: "Paused" });
    await panel.getByRole("button", { name: "Change status", exact: true }).click();
    await expect(panel.getByRole("status")).toHaveText("Status changed to Paused.");
    await expect(memberRow(admin, names.m2).getByRole("cell").nth(1)).toHaveText("Paused");
    await expect(memberRow(admin, names.m1).getByRole("cell").nth(1)).toHaveText("Active");

    // a fresh load: the audit trail lists every action, with names, newest first
    await admin.goto("/app/admin");
    await expect(audit(admin, "gym.created")).toHaveCount(1);
    await expect(audit(admin, "gym.admin_appointed")).toHaveCount(1);
    await expect(audit(admin, "membership.joined")).toHaveCount(4);
    await expect(audit(admin, "user.role_changed")).toHaveCount(2);
    await expect(
      audit(admin, "user.role_changed").filter({
        hasText: `Changed ${names.a}'s role from Member to Trainer`,
      }),
    ).toHaveCount(1);
    await expect(audit(admin, "assignment.created")).toHaveCount(2);
    await expect(
      audit(admin, "assignment.created").filter({
        hasText: `Assigned ${names.a} as trainer of ${names.m1}`,
      }),
    ).toHaveCount(1);
    await expect(audit(admin, "membership.status_changed")).toHaveCount(1);
    await expect(audit(admin, "membership.status_changed")).toContainText(
      `Changed ${names.m2}'s status from Active to Paused`,
    );
    await expectNoSeriousA11yIssues(admin, "gym admin page");
  });

  await test.step("trainer A: only member 1; opens plan and progress; changes the plan with a reason", async () => {
    await trainerA.goto("/app/trainer");
    await expect(trainerA.getByRole("heading", { level: 1, name: "My members" })).toBeVisible();
    const rows = visible(trainerA, "trainer-member-row");
    await expect(rows).toHaveCount(1);
    await expect(rows.getByRole("rowheader")).toHaveText(names.m1);
    await expect(visible(trainerA, "no-escalations")).toBeVisible();
    await expectNoSeriousA11yIssues(trainerA, "trainer page");

    await rows.getByRole("link", { name: names.m1 }).click();
    await expect(trainerA).toHaveURL(new RegExp(`/app/trainer/members/${who.m1.userId}$`));
    await expect(trainerA.getByRole("heading", { level: 1, name: names.m1 })).toBeVisible();
    await expect(visible(trainerA, "trainer-member-facts")).toContainText("Active");
    await expect(
      trainerA.getByRole("heading", { level: 2, name: "Current plan · version 1" }),
    ).toBeVisible();
    await expect(visible(trainerA, "plan-view")).toBeVisible();
    await expect(
      trainerA.getByRole("heading", { level: 2, name: /^Progress, last \d+ weeks$/ }),
    ).toBeVisible();
    await expect(visible(trainerA, "trainer-plan-version")).toHaveCount(1);
    await expectNoSeriousA11yIssues(trainerA, "trainer member page");

    const form = visible(trainerA, "trainer-change-form");
    const sets = form.getByLabel("Sets", { exact: true });
    const before = Number(await sets.inputValue());
    await sets.fill(String(before > 1 ? before - 1 : before + 1));
    await form.getByLabel(`Reason (shown to ${names.m1})`).fill(planReason);
    await form.getByRole("button", { name: "Change plan" }).click();
    await expect(form.getByTestId("trainer-change-done")).toContainText(
      `Saved: version 2 is now ${names.m1}'s plan.`,
    );

    await trainerA.reload();
    await expect(
      trainerA.getByRole("heading", { level: 2, name: "Current plan · version 2" }),
    ).toBeVisible();
    const versions = visible(trainerA, "trainer-plan-version");
    await expect(versions).toHaveCount(2);
    await expect(versions.nth(0)).toHaveAttribute("data-plan-source", "trainer");
    await expect(versions.nth(0).getByTestId("trainer-plan-version-source")).toHaveText(
      `Changed by trainer. Why: ${planReason}`,
    );
    await expect(versions.nth(1)).toHaveAttribute("data-plan-source", "generated");
  });

  await test.step("member 1 sees the trainer's change and asks the trainer about technique", async () => {
    await member1.goto("/app/plan");
    await expect(member1.getByTestId("plan-version-label")).toHaveText("· version 2");
    await expect(visible(member1, "trainer-change-notice")).toHaveText(
      `Changed by your trainer: ${planReason}`,
    );
    const ask = visible(member1, "ask-trainer");
    await expect(ask.getByRole("heading", { name: `Need ${names.a}'s help?` })).toBeVisible();
    await ask.getByRole("button", { name: "Ask my trainer" }).click();
    await ask.getByLabel("What is it about?").selectOption({ label: "A question about technique" });
    await ask.getByLabel(`Note for ${names.a} (optional)`).fill(askNote);
    await ask.getByRole("button", { name: "Send request" }).click();
    await expect(visible(member1, "open-request")).toContainText(
      "A question about technique: Sent to your trainer",
    );
  });

  await test.step("trainer A acknowledges and resolves it with advice and a note", async () => {
    await trainerA.goto("/app/trainer");
    const item = visible(trainerA, "escalation");
    await expect(item).toHaveCount(1);
    await expect(item.getByRole("heading", { level: 3 })).toHaveText(
      `${names.m1}: Technique question`,
    );
    await expect(item).toHaveAttribute("data-status", "open");
    await expect(item).toContainText(askNote);
    await expect(visible(trainerA, "trainer-member-row").getByRole("cell").nth(3)).toHaveText("1");

    // at phone width, with the keyboard only: Space acknowledges, the resolution is chosen with
    // the arrow keys, the note is typed, and Enter on "Resolve" sends it
    await trainerA.setViewportSize(PHONE);
    await expectNoHorizontalScroll(trainerA, "trainer page at phone width");
    const acknowledge = item.getByRole("button", { name: "Acknowledge" });
    await acknowledge.focus();
    await trainerA.keyboard.press("Space");
    await expect(item).toHaveAttribute("data-status", "acknowledged");
    await expect(acknowledge).toHaveCount(0);
    const resolution = item.getByLabel("Resolution");
    await resolution.focus();
    for (let i = 0; i < 5 && (await resolution.inputValue()) !== "advice_given"; i++) {
      await trainerA.keyboard.press("ArrowDown");
    }
    await expect(resolution).toHaveValue("advice_given");
    await trainerA.keyboard.press("Tab");
    const note = item.getByLabel("Note for the member (optional)");
    await expect(note).toBeFocused();
    await trainerA.keyboard.type(answer);
    await trainerA.keyboard.press("Tab");
    await expect(item.getByRole("button", { name: "Resolve" })).toBeFocused();
    await trainerA.keyboard.press("Enter");
    await expect(visible(trainerA, "no-escalations")).toBeVisible();
  });

  await test.step("member 1 sees the resolution and the trainer's note", async () => {
    await member1.goto("/app/gym");
    const req = visible(member1, "my-request");
    await expect(req).toHaveCount(1);
    await expect(req).toHaveAttribute("data-status", "resolved");
    await expect(req.getByTestId("my-request-status")).toContainText("Answered · Advice given");
    await expect(req.getByTestId("my-request-answer")).toHaveText(`Your trainer wrote: ${answer}`);
    await expect(visible(member1, "my-gym-your-trainer")).toHaveText(names.a);
    await expect(visible(member1, "ask-trainer")).toBeVisible(); // nothing open any more
    await expectNoSeriousA11yIssues(member1, "member gym page");
  });

  await test.step("the trainer's plan change and the escalation are in the gym's audit trail", async () => {
    await admin.goto("/app/admin");
    await expect(audit(admin, "plan.modified_by_trainer")).toContainText(
      `Changed ${names.m1}'s plan`,
    );
    for (const action of ["escalation.created", "escalation.acknowledged", "escalation.resolved"]) {
      await expect(audit(admin, action)).toHaveCount(1);
    }
    await expect(audit(admin, "escalation.resolved")).toContainText("(Advice given)");
    // free text never reaches the audit trail
    await expect(visible(admin, "audit-trail")).not.toContainText(planReason);
    await expect(visible(admin, "audit-trail")).not.toContainText(answer);
  });

  await test.step("denials: trainer B, the paused member and members see nothing they shouldn't", async () => {
    const m1Detail = `/trainer/members/${who.m1.userId}`;

    // trainer B is a trainer of the same gym but not assigned: nothing, on the page or the API
    await trainerB.goto("/app/trainer");
    await expect(trainerB.getByRole("heading", { level: 1, name: "My members" })).toBeVisible();
    await expect(visible(trainerB, "no-members")).toBeVisible();
    await expect(visible(trainerB, "trainer-member-row")).toHaveCount(0);
    await expect(visible(trainerB, "no-escalations")).toBeVisible();
    await expectNotFound(trainerB, `/app${m1Detail}`);
    expect((await apiGet(request, who.b, m1Detail)).status(), "trainer B GET member 1").toBe(404);

    // trainer A: member 1 yes; paused member 2 (still assigned) no
    expect((await apiGet(request, who.a, m1Detail)).status(), "trainer A GET member 1").toBe(200);
    await expectNotFound(trainerA, `/app/trainer/members/${who.m2.userId}`);
    expect(
      (await apiGet(request, who.a, `/trainer/members/${who.m2.userId}`)).status(),
      "trainer A GET paused member 2",
    ).toBe(404);

    // member 2 cannot open member 1's plan or training
    const current = await apiGet(request, who.m1, "/training-plans/current");
    expect(current.status()).toBe(200);
    const planId = ((await current.json()) as { id: string }).id;
    await expectNotFound(member2, `/app/plan/${planId}`);
    expect((await apiGet(request, who.m2, `/training-plans/${planId}`)).status()).toBe(404);
    await expectNotFound(member2, `/app${m1Detail}`);
    expect((await apiGet(request, who.m2, m1Detail)).status(), "member 2 GET member 1").toBe(404);

    // the gym admin page and API, as a member: not found
    await expectNotFound(member1, "/app/admin");
    await expect(member1.getByTestId("gym-members")).toHaveCount(0);
    expect(
      (await apiGet(request, who.m1, `/admin/gyms/${gymId}/members`)).status(),
      "member GET the gym's members",
    ).toBe(404);
    expect(
      (await apiGet(request, who.a, `/admin/gyms/${gymId}/audit-events`)).status(),
      "trainer GET the gym's audit trail",
    ).toBe(404);
  });

  for (const page of [platform, admin, trainerA, trainerB, member1, member2]) {
    await page.context().close();
  }
});
