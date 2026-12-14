// M4 S4 (FR-04/05/06/07): the live page for the push-up, with the real pose model in the real
// worker on Chrome's fake camera. The feed is the generated push-up mannequin from a low side
// camera (fake-camera.ts: PUSH_UP_FEED_PLAN): 5 full-depth reps, an empty room for the 4th loop.
// No real person, known ground truth. The squat's equivalents are live-coaching.spec.ts and
// live-cues.spec.ts; a curl spec would follow the same shape when curl
// tracking lands (curl tracking is deferred to M5 by owner decision (2026-12-15, see ADR-0015 status); in M4 the curl stays a 3D demo with manual sets).
import { PUSH_UP_RULES, PUSH_UP_RULESET } from "@fitpilot/exercise-rules";
import { SessionEvent } from "@fitpilot/exercise-contracts";
import { expect, type Page, test } from "@playwright/test";
import { logNonGetRequests, nonGetWhileLive } from "./camera-window";
import { PUSH_UP_FEED_REPS } from "./fake-camera";
import { signUp } from "./helpers";

const coach = (page: Page) => page.getByTestId("live-coach").filter({ visible: true });
const status = (page: Page) => page.getByTestId("tracking-status").filter({ visible: true });
const DECLARED_RULES: string[] = PUSH_UP_RULES.map((r) => r.rule_id);

test("push-up: reps are counted on the mannequin feed, frozen while nobody is in view, nothing is sent while the camera runs", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await signUp(page);
  await page.goto("/app/exercises/push_up");
  // the exercise page offers the camera because an analyzer exists for push_up
  await page.getByRole("link", { name: "Track your reps with the camera" }).click();
  await expect(page).toHaveURL(/\/app\/exercises\/push_up\/live$/);

  // FR-04 placement, from the catalogue's side view, and the first-rep note (documented choice:
  // we tell the member rather than delay the count).
  const before = page.getByRole("heading", { name: "Before you start" }).filter({ visible: true });
  const instructions = before.locator("xpath=..");
  await expect(instructions).toContainText("floor level");
  await expect(instructions).toContainText("side-on");
  await expect(instructions).toContainText("first rep may be counted from the bottom");
  await expect(instructions).not.toContainText("Stand side-on");

  // Nothing leaves the device while the camera runs; nothing goes off-origin at all.
  const origin = new URL(page.url()).origin;
  let cameraRunning = false;
  const sent: string[] = [];
  const offOrigin: string[] = [];
  page.on("request", (r) => {
    const own = new URL(r.url()).origin === origin;
    if (!own) offOrigin.push(`${r.method()} ${r.url()}`);
    else if (cameraRunning && r.method() !== "GET") sent.push(`${r.method()} ${r.url()}`);
  });

  await logNonGetRequests(page);
  cameraRunning = true;
  await page.getByRole("button", { name: "Start camera" }).click();
  await expect(coach(page)).toHaveAttribute("data-session", "running", { timeout: 60_000 });

  const samples: { status: string; issue: string; reps: number; state: string }[] = [];
  await expect
    .poll(
      async () => {
        // one DOM read, so status, issue, count and the pause note are from the same moment
        const s = await coach(page).evaluate((root) => ({
          status: root.querySelector<HTMLElement>("[data-testid=tracking-status]")!.dataset.status!,
          issue: root.querySelector<HTMLElement>("[data-testid=tracking-status]")!.dataset.issue!,
          reps: Number(root.querySelector("[data-testid=rep-count]")!.textContent),
          state: root.querySelector("[data-testid=rep-state]")!.textContent ?? "",
        }));
        samples.push(s);
        return s.reps;
      },
      { timeout: 90_000, intervals: [250] },
    )
    .toBe(PUSH_UP_FEED_REPS);
  const recordedLive = await page.evaluate(() => window.__fitpilotLiveEvents ?? []);

  // The empty-room loop was reported as "nobody in view" with the count explicitly paused and
  // frozen, and push-up (not squat) wording was used.
  const hidden = samples.filter((s) => s.issue === "no_person" && s.reps > 0);
  expect(hidden.length, JSON.stringify(samples.slice(-30))).toBeGreaterThan(5);
  expect(new Set(hidden.map((s) => s.reps)).size).toBe(1);
  expect(hidden.every((s) => s.state.includes("Reps paused"))).toBe(true);
  // The count never goes down, and never moves while the member is shown nobody in view.
  // (It may move while the shown status still says "unreliable": the tracking monitor changes
  // what it shows only after 300 ms, so the DOM is not evidence for the frame that counted a
  // rep. That evidence is the recorded event below, and count-reliability.test.ts per frame.)
  for (let i = 1; i < samples.length; i++) {
    const [a, b] = [samples[i - 1]!, samples[i]!];
    expect(b.reps).toBeGreaterThanOrEqual(a.reps);
    if (b.reps > a.reps) expect([a.issue, b.issue]).not.toEqual(["no_person", "no_person"]);
  }
  await expect(status(page)).not.toContainText(/Stand side-on/);

  cameraRunning = false; // the camera is on until Stop; the upload after it is allowed
  await page.getByRole("button", { name: "Stop camera" }).click();
  await expect(page.getByTestId("final-reps")).toHaveText(`${PUSH_UP_FEED_REPS} reps counted.`);
  expect(await page.locator("video").evaluate((v: HTMLVideoElement) => v.srcObject)).toBeNull();
  expect(sent, "no non-GET request while the camera runs").toEqual([]);
  expect(
    await nonGetWhileLive(page),
    "no non-GET request was initiated while a camera stream was live",
  ).toEqual([]);
  expect(offOrigin, "nothing to another origin, ever").toEqual([]);

  // Recorded events: valid, only this exercise, every cue shown grounded in a declared rule with
  // the measurements behind it (the feed is full depth, so usually none).
  const events = (await page.evaluate(() => window.__fitpilotLiveEvents ?? [])) as SessionEvent[];
  for (const e of events) expect(SessionEvent.safeParse(e).success, JSON.stringify(e)).toBe(true);
  expect(events.slice(0, recordedLive.length)).toEqual(recordedLive);
  for (const e of events) expect(e).toMatchObject({ exercise_id: "push_up" });
  const shown = events.filter((e) => e.type === "feedback_shown");
  for (const e of shown) {
    expect(DECLARED_RULES, JSON.stringify(e)).toContain(e.rule_id);
    expect(Object.keys(e.measurements).length, JSON.stringify(e)).toBeGreaterThan(0);
    for (const v of Object.values(e.measurements)) expect(Number.isFinite(v)).toBe(true);
  }
  // Each rep was counted on a frame whose own tracking confidence (the analyzer's minimum
  // visibility over the required landmarks, recorded with the rep) clears the reliability bar:
  // a rep counted on an unreliable frame fails here, whatever the DOM showed a moment later.
  const counted = events.filter((e) => e.type === "rep_completed");
  expect(counted).toHaveLength(PUSH_UP_FEED_REPS);
  for (const e of counted) {
    expect(e.tracking_confidence, JSON.stringify(e)).toBeGreaterThanOrEqual(
      PUSH_UP_RULESET.minVisibility,
    );
  }
  expect(events.at(-1)).toMatchObject({ type: "set_completed", reps: PUSH_UP_FEED_REPS });
  expect(events).toContainEqual(
    expect.objectContaining({ type: "tracking_degraded", reason: "no_person" }),
  );
  // Only derived fields: nothing frame- or landmark-shaped (ADR-0011 §1).
  expect(JSON.stringify(events)).not.toMatch(/landmark|"x"|"y"|image|frame/);

  // Any cue still on screen came from a declared push-up rule (never a squat one or free text).
  for (const id of await page
    .locator("[data-testid=active-cue]")
    .evaluateAll((els) => els.map((el) => (el as HTMLElement).dataset.ruleId ?? ""))) {
    expect(DECLARED_RULES).toContain(id);
  }
});

test("exercises without an analyzer keep the manual path: no camera link, no live page", async ({
  page,
}) => {
  await signUp(page);
  // the curl has a 3D demo but no analyzer (deferred to M5, owner decision; ADR-0015): neither the library nor the live URL
  // offers a camera
  await page.goto("/app/exercises/dumbbell_biceps_curl");
  await expect(page.getByRole("link", { name: "Track your reps with the camera" })).toHaveCount(0);
  await page.goto("/app/exercises/dumbbell_biceps_curl/live");
  await expect(
    page.getByText(/Live camera tracking isn.t available for Dumbbell Biceps Curl/),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start camera" })).toHaveCount(0);
});
