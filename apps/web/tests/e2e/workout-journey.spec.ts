// M3 EXIT (blueprint §11): "the member can receive a plan, follow a demonstration, complete a
// tracked workout, and see a saved session summary." One journey through the real UI: the fake
// LLM provider writes the plan, the real pose model in the real worker counts a squat set on
// Chrome's fake camera (the generated mannequin, no real person: fake-camera.ts SHALLOW feed with
// known reps, one empty-room loop and a cue-triggering depth), the remaining exercises are logged
// by hand or skipped, and the saved summary survives a reload. A second member is denied.
import { SessionEvent } from "@fitpilot/exercise-contracts";
import { devices, expect, test, type Page } from "@playwright/test";
import { PUSH_UP_CAMERA_Y4M, PUSH_UP_FEED_REPS, SHALLOW_FEED_REPS } from "./fake-camera";
import { onboard, signUp } from "./helpers";

const runner = (page: Page) => page.getByTestId("workout-runner").filter({ visible: true });
const coach = (page: Page) => page.getByTestId("live-coach").filter({ visible: true });
const status = (page: Page) => page.getByTestId("tracking-status").filter({ visible: true });
const reps = (page: Page) => page.getByTestId("rep-count").filter({ visible: true });
const viewer = (page: Page) => page.getByTestId("exercise-viewer").filter({ visible: true });
const phaseLabel = (page: Page) => page.getByTestId("viewer-phase").filter({ visible: true });
const visible = (page: Page, testId: string) => page.getByTestId(testId).filter({ visible: true });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).filter({ visible: true });

const NOT_FOUND = "This page could not be found.";

test("EXIT: plan -> demo -> tracked workout -> saved summary; another member is denied", async ({
  page,
  browser,
}) => {
  test.setTimeout(240_000);
  // CI and `make e2e` never reach a live model: the API runs with the fake provider (scripts/e2e.sh).
  expect(process.env.LLM_PROVIDER, "e2e must run the fake LLM provider").toBe("fake");

  // 1. Sign up and onboard.
  await signUp(page);
  await onboard(page);

  // 2. Generate a plan.
  await page.goto("/app/plan");
  await page.getByRole("button", { name: "Generate my plan" }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  const planHref = await page
    .getByTestId("plan-version")
    .first()
    .getByRole("link")
    .getAttribute("href");
  expect(planHref).toMatch(/^\/app\/plan\/[0-9a-f-]{36}$/);

  // 3. Open today's workout (Monday: deterministic whatever day this runs) and its squat demo.
  await page.getByRole("button", { name: "Start Monday's workout", exact: true }).click();
  await expect(page).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}$/);
  const workoutUrl = page.url();
  await expect(runner(page)).toBeVisible();
  await expect(runner(page)).toHaveAttribute("data-current-exercise", "bodyweight_squat");
  await page.emulateMedia({ reducedMotion: "reduce" }); // no autoplay: start from Standing
  await runner(page).getByRole("link", { name: "Watch the 3D demo" }).click();
  await expect(page).toHaveURL(/\/app\/exercises\/bodyweight_squat$/);
  await expect(viewer(page)).toHaveAttribute("data-status", /ready|paused|playing/);
  await expect(viewer(page).locator("canvas")).toBeVisible(); // real WebGL
  await button(page, "Reset").click();
  await expect(phaseLabel(page)).toHaveText("Standing · 0.0 / 4.0 s");
  await button(page, "Play").click();
  await expect(viewer(page)).toHaveAttribute("data-status", "playing");
  await expect(phaseLabel(page)).toContainText("Descending", { timeout: 8000 });
  await page.emulateMedia({ reducedMotion: "no-preference" });

  // Back to the runner, where the member left off.
  await page.goBack();
  await expect(page).toHaveURL(workoutUrl);
  await expect(runner(page)).toHaveAttribute("data-current-exercise", "bodyweight_squat");

  // 4. A camera-tracked squat set, with consent. Watch every request the page makes.
  const origin = new URL(page.url()).origin;
  let cameraRunning = false;
  const duringCamera: string[] = [];
  const offOrigin: string[] = [];
  const bodies: { type: string; body: string }[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).origin !== origin) offOrigin.push(`${r.method()} ${r.url()}`);
    if (r.method() !== "GET") {
      if (cameraRunning) duringCamera.push(`${r.method()} ${r.url()}`);
      bodies.push({ type: r.headers()["content-type"] ?? "", body: r.postData() ?? "" });
    }
  });

  await expect(page.getByTestId("tracking-consent")).toBeVisible();
  await page.getByRole("button", { name: "Save my tracking data" }).click();
  cameraRunning = true;
  await page.getByRole("button", { name: "Start camera" }).click();
  await expect(coach(page)).toHaveAttribute("data-session", "running", { timeout: 60_000 });

  const samples: { status: string; issue: string; reps: number }[] = [];
  const latency: number[] = [];
  await expect
    .poll(
      async () => {
        const s = {
          status: (await status(page).getAttribute("data-status")) ?? "",
          issue: (await status(page).getAttribute("data-issue")) ?? "",
          reps: Number(await reps(page).textContent()),
        };
        samples.push(s);
        const l = await coach(page).evaluate((el) => el.dataset.latencyMs);
        if (l) latency.push(Number(l));
        return s.reps;
      },
      { timeout: 120_000, intervals: [250] },
    )
    .toBe(SHALLOW_FEED_REPS);

  // The empty-room loop: tracking reported unreliable and the count held still.
  const hidden = samples.filter((s) => s.issue === "no_person" && s.reps > 0);
  expect(hidden.length, JSON.stringify(samples)).toBeGreaterThan(5);
  expect(new Set(hidden.map((s) => s.reps)).size).toBe(1);

  await page.getByRole("button", { name: "Stop camera" }).click();
  cameraRunning = false;
  await expect(page.getByTestId("final-reps")).toHaveText(`${SHALLOW_FEED_REPS} reps counted.`);
  expect(await page.locator("video").evaluate((v: HTMLVideoElement) => v.srcObject)).toBeNull();
  expect(duringCamera, "no non-GET request while the camera ran").toEqual([]);
  expect(offOrigin, "nothing to another origin").toEqual([]);
  const sorted = [...latency].sort((a, b) => a - b);
  console.log(
    `journey: ${SHALLOW_FEED_REPS} reps counted; pipeline latency median ${sorted[Math.floor(sorted.length / 2)]} ms (n=${latency.length})`,
  );

  const save = runner(page).getByTestId("save-tracked-set");
  await expect(save.getByRole("heading")).toContainText(`${SHALLOW_FEED_REPS} reps counted`);
  await save.getByLabel("How hard was it? (optional)").selectOption("5");
  await save.getByRole("button", { name: "Save set", exact: true }).click();
  await expect(
    runner(page).locator('[data-testid="runner-exercise"][data-exercise-id="bodyweight_squat"]'),
  ).not.toHaveAttribute("data-state", "todo");

  // 5. The rest of the workout: skip the next exercise with a reason, log every set of the others.
  const r = runner(page);
  let skipped: string | null = null;
  const logged: Record<string, number> = {};
  for (let guard = 0; guard < 60; guard++) {
    const phase = await r.getAttribute("data-phase");
    if (phase === "finish") break;
    if (phase === "rest") {
      await r.getByRole("button", { name: "Skip rest" }).click();
      continue;
    }
    const id = (await r.getAttribute("data-current-exercise"))!;
    const setNumber = await r.getAttribute("data-set-number");
    const byCamera = r.getByRole("button", { name: "Log this set by hand instead" });
    if (id === "bodyweight_squat") {
      // further squat sets (if the plan has them) are logged by hand
      if (await byCamera.isVisible()) await byCamera.click();
      await r.getByRole("button", { name: "Save set", exact: true }).click();
    } else if (skipped === null) {
      await r.getByLabel("Why skip it? (optional)").selectOption("no_time");
      await r.getByRole("button", { name: "Skip exercise" }).click();
      skipped = id;
    } else {
      if (await byCamera.isVisible()) await byCamera.click();
      await r.getByRole("button", { name: "Save set", exact: true }).click();
      logged[id] = (logged[id] ?? 0) + 1;
    }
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
  expect(skipped).not.toBeNull();
  expect(Object.keys(logged).length).toBeGreaterThan(0);

  // 6. Complete, reload, and read the saved summary.
  await expect(r.getByTestId("finish-panel")).toBeVisible();
  await r.getByRole("button", { name: "Complete workout" }).click();
  await expect(page).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}\/summary$/);
  const summaryUrl = page.url();
  await page.reload();
  await expect(page.getByTestId("session-summary")).toBeVisible();

  const squat = page.locator(
    '[data-testid="summary-exercise"][data-exercise-id="bodyweight_squat"]',
  );
  await expect(squat).toHaveAttribute("data-tracked", "true");
  const trackedSet = squat.locator('[data-testid="summary-set"][data-source="tracked"]');
  await expect(trackedSet).toHaveCount(1);
  await expect(trackedSet).toContainText(`${SHALLOW_FEED_REPS} reps`);
  await expect(trackedSet).toContainText("felt 5 out of 10");
  const cues = squat.getByTestId("summary-cue");
  expect(await cues.count()).toBeGreaterThan(0);
  for (const cue of await cues.all()) {
    await expect(cue).toHaveAttribute("data-rule-id", "squat.depth.shallow");
    await expect(cue).toContainText("Smallest knee angle in the rep");
    await expect(cue).toContainText("Rule squat.depth.shallow, version");
  }
  const spans = squat.getByTestId("summary-tracking").locator("li");
  expect(await spans.count()).toBeGreaterThan(0);
  await expect(spans.first()).toHaveAttribute("data-reason", "no_person");

  const skippedSection = page.locator(
    `[data-testid="summary-exercise"][data-exercise-id="${skipped}"]`,
  );
  await expect(skippedSection).toHaveAttribute("data-status", "skipped");
  await expect(skippedSection).toContainText("short on time");
  for (const [id, n] of Object.entries(logged)) {
    const section = page.locator(`[data-testid="summary-exercise"][data-exercise-id="${id}"]`);
    await expect(section).toHaveAttribute("data-tracked", "false");
    await expect(section.getByTestId("summary-set")).toHaveCount(n);
    await expect(section.getByTestId("summary-set").first()).toHaveAttribute(
      "data-source",
      "manual",
    );
  }

  // Everything uploaded was derived data: no frames, no landmarks.
  expect(bodies.length).toBeGreaterThan(0);
  for (const req of bodies) {
    expect(req.type).not.toMatch(/^(image|video)\//);
    expect(req.body).not.toMatch(/data:image|landmarks|"visibility"|"x"\s*:|"y"\s*:|"z"\s*:/);
  }

  // 7. A second member, in a separate browser context, finds neither the session nor the plan.
  const other = await browser.newContext();
  try {
    const b = await other.newPage();
    await signUp(b);
    for (const url of [summaryUrl, workoutUrl, planHref!]) {
      // The API answers 404; the page renders Next's not-found view (streamed, so the HTTP
      // status of the document itself is already 200 by then).
      await b.goto(url);
      await expect(b.getByText(NOT_FOUND)).toBeVisible();
      for (const id of ["session-summary", "workout-runner", "plan-view"]) {
        await expect(b.getByTestId(id)).toHaveCount(0);
      }
    }
  } finally {
    await other.close();
  }

  // The owner still sees it.
  await page.goto(summaryUrl);
  await expect(page.getByTestId("session-summary")).toBeVisible();
});

// ---------------------------------------------------------------------------------------------
// M4 EXIT (blueprint §11): "the supported member journey works end to end across all three
// initial exercises." Scope by owner decision (ADR-0015, status 2026-12-15): the squat and the
// push-up are tracked live on their mannequin feeds; the dumbbell biceps curl is a 3D demo with
// manually logged sets (live curl tracking is M5).
//
// One test, one member, two real-model camera sets:
//  - Chrome's fake camera plays ONE file per browser launch. The squat uses this project's shallow
//    squat feed (playwright.config.ts, "live-cues"); the push-up needs its own feed, so the member
//    carries on in a second browser launched on the push-up feed, signed in with the first
//    browser's storage state. Both browsers talk to the same server-side workout.
//  - The fake planner's Monday for this profile is squat, curl, row, glute bridge, plank, push-up
//    (asserted below), so no plan seeding is needed. Row, bridge and plank are skipped.
//  - The S6 adjustment rule needs the SAME plan day completed twice with every planned set of an
//    exercise at target. Choice: the journey is workout 1; workout 2 is the same Monday logged by
//    hand at the plan's targets (a second full camera journey adds minutes and no new coverage).
//    Only the curl meets the rule in both (tracked sets count fewer reps than planned, and the row,
//    bridge and plank were skipped in workout 1), so exactly one suggestion is expected.
const SQUAT = "bodyweight_squat";
const CURL = "dumbbell_biceps_curl";
const PUSH_UP = "push_up";
const SKIPPED = ["dumbbell_row", "glute_bridge", "plank"];
const FAKE_MEDIA = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"];

type Watch = {
  cameraRunning: boolean;
  duringCamera: string[];
  offOrigin: string[];
  bodies: { type: string; body: string }[];
};

function watchRequests(page: Page, origin: string): Watch {
  const w: Watch = { cameraRunning: false, duringCamera: [], offOrigin: [], bodies: [] };
  page.on("request", (r) => {
    if (new URL(r.url()).origin !== origin) w.offOrigin.push(`${r.method()} ${r.url()}`);
    if (r.method() !== "GET") {
      if (w.cameraRunning) w.duringCamera.push(`${r.method()} ${r.url()}`);
      w.bodies.push({ type: r.headers()["content-type"] ?? "", body: r.postData() ?? "" });
    }
  });
  return w;
}

/** Open the exercise's demo from the runner, play it, and come back to where the member was. */
async function watchDemo(
  page: Page,
  id: string,
  demo: { first: string; total: string; playing: string },
) {
  const workoutUrl = page.url();
  await expect(runner(page)).toHaveAttribute("data-current-exercise", id);
  await page.emulateMedia({ reducedMotion: "reduce" }); // no autoplay: start from the first phase
  await runner(page).getByRole("link", { name: "Watch the 3D demo" }).click();
  await expect(page).toHaveURL(new RegExp(`/app/exercises/${id}$`));
  await expect(viewer(page)).toHaveAttribute("data-status", /ready|paused|playing/);
  await expect(viewer(page).locator("canvas")).toBeVisible(); // real WebGL
  await button(page, "Reset").click();
  await expect(phaseLabel(page)).toHaveText(`${demo.first} · 0.0 / ${demo.total} s`);
  await button(page, "Play").click();
  await expect(viewer(page)).toHaveAttribute("data-status", "playing");
  await expect(phaseLabel(page)).toContainText(demo.playing, { timeout: 8000 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goBack();
  await expect(page).toHaveURL(workoutUrl);
  await expect(runner(page)).toHaveAttribute("data-current-exercise", id);
}

/** Wait until the runner has moved past the step it was on. */
async function movedOn(page: Page, id: string, setNumber: string | null) {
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

/**
 * Hand-log sets at the plan's target (the form default), skipping rests, until the runner reaches
 * `stopAt` (or the finish panel). Exercises in `skip` are skipped with a reason.
 */
async function logByHand(page: Page, opts: { stopAt?: string; skip?: string[] } = {}) {
  const r = runner(page);
  for (let guard = 0; guard < 80; guard++) {
    const phase = await r.getAttribute("data-phase");
    if (phase === "finish") return;
    if (phase === "rest") {
      await r.getByRole("button", { name: "Skip rest" }).click();
      continue;
    }
    const id = (await r.getAttribute("data-current-exercise"))!;
    if (id === opts.stopAt) return;
    const setNumber = await r.getAttribute("data-set-number");
    if (opts.skip?.includes(id)) {
      await r.getByLabel("Why skip it? (optional)").selectOption("no_time");
      await r.getByRole("button", { name: "Skip exercise" }).click();
    } else {
      const byCamera = r.getByRole("button", { name: "Log this set by hand instead" });
      if (await byCamera.isVisible()) await byCamera.click();
      await r.getByRole("button", { name: "Save set", exact: true }).click();
    }
    await movedOn(page, id, setNumber);
  }
  throw new Error("the workout did not reach the expected step");
}

/** One consented camera set on the current exercise's feed, up to `expected` counted reps. */
async function trackOneSet(
  page: Page,
  w: Watch,
  exerciseId: string,
  expected: number,
  consentFirst: boolean,
) {
  const consent = page.getByTestId("tracking-consent");
  if (consentFirst) await expect(consent).toBeVisible();
  if (await consent.isVisible()) {
    await page.getByRole("button", { name: "Save my tracking data" }).click();
    await expect(consent).toBeHidden(); // the consent request has finished before the camera starts
  }
  // Every non-GET request the page makes is also logged in the page itself, with whether a camera
  // stream was live at the moment the request was initiated. Playwright only learns about a
  // request after the fact, so on its own it cannot tell a request sent just before the camera
  // stopped from the upload the outbox starts the instant the camera is off (ADR-0011 §2).
  await page.evaluate(() => {
    const w = window as unknown as { __nonGet?: { method: string; url: string; live: boolean }[] };
    w.__nonGet = [];
    if ((window.fetch as { __logged?: boolean }).__logged) return;
    const original = window.fetch;
    const logged = function (this: unknown, input: RequestInfo | URL, init?: RequestInit) {
      const method = (
        init?.method ?? (input instanceof Request ? input.method : "GET")
      ).toUpperCase();
      if (method !== "GET" && method !== "HEAD") {
        const live = [...document.querySelectorAll("video")].some((v) => v.srcObject !== null);
        w.__nonGet?.push({
          method,
          url: input instanceof Request ? input.url : String(input),
          live,
        });
      }
      return original.call(window, input, init);
    };
    (logged as { __logged?: boolean }).__logged = true;
    window.fetch = logged as typeof window.fetch;
  });
  w.cameraRunning = true;
  await page.getByRole("button", { name: "Start camera" }).click();
  await expect(coach(page)).toHaveAttribute("data-session", "running", { timeout: 60_000 });

  const samples: { status: string; issue: string; reps: number }[] = [];
  await expect
    .poll(
      async () => {
        // one DOM read, so status, issue and count are from the same moment
        const s = await coach(page).evaluate((root) => ({
          status: root.querySelector<HTMLElement>("[data-testid=tracking-status]")!.dataset.status!,
          issue: root.querySelector<HTMLElement>("[data-testid=tracking-status]")!.dataset.issue!,
          reps: Number(root.querySelector("[data-testid=rep-count]")!.textContent),
        }));
        samples.push(s);
        return s.reps;
      },
      { timeout: 120_000, intervals: [250] },
    )
    .toBe(expected);

  // The empty-room loop: tracking reported unreliable and the count held still. The count never
  // goes down, and it never moves between two frames that both show nobody in view.
  const hidden = samples.filter((s) => s.issue === "no_person" && s.reps > 0);
  expect(hidden.length, JSON.stringify(samples.slice(-30))).toBeGreaterThan(5);
  expect(new Set(hidden.map((s) => s.reps)).size).toBe(1);
  for (let i = 1; i < samples.length; i++) {
    const [a, b] = [samples[i - 1]!, samples[i]!];
    expect(b.reps).toBeGreaterThanOrEqual(a.reps);
    if (b.reps > a.reps) expect([a.issue, b.issue]).not.toEqual(["no_person", "no_person"]);
  }

  // The camera is certainly on until Stop is pressed. The upload that follows a stop is allowed,
  // and may be initiated before Playwright's click() resolves, so the window ends here and the
  // in-page log below covers the stop itself.
  w.cameraRunning = false;
  await page.getByRole("button", { name: "Stop camera" }).click();
  await expect(page.getByTestId("final-reps")).toHaveText(`${expected} reps counted.`);
  expect(await page.locator("video").evaluate((v: HTMLVideoElement) => v.srcObject)).toBeNull();
  expect(w.duringCamera, "no non-GET request while the camera ran").toEqual([]);
  const initiated = await page.evaluate(
    () =>
      (window as unknown as { __nonGet: { method: string; url: string; live: boolean }[] })
        .__nonGet,
  );
  expect(
    initiated.filter((r) => r.live),
    "no non-GET request was initiated while a camera stream was live",
  ).toEqual([]);
  expect(w.offOrigin, "nothing to another origin").toEqual([]);

  const save = runner(page).getByTestId("save-tracked-set");
  await expect(save.getByRole("heading")).toContainText(`${expected} reps counted`);
  await save.getByLabel("How hard was it? (optional)").selectOption("5");
  await save.getByRole("button", { name: "Save set", exact: true }).click();
  await expect(
    runner(page).locator(`[data-testid="runner-exercise"][data-exercise-id="${exerciseId}"]`),
  ).not.toHaveAttribute("data-state", "todo");
}

const sectionOf = (page: Page, id: string) =>
  page.locator(`[data-testid="summary-exercise"][data-exercise-id="${id}"]`);

/** Every cue shown for a tracked exercise names a declared rule of THAT exercise and its numbers. */
async function expectGroundedCues(page: Page, id: string, prefix: string) {
  for (const cue of await sectionOf(page, id).getByTestId("summary-cue").all()) {
    expect(await cue.getAttribute("data-rule-id")).toMatch(new RegExp(`^${prefix}\\.`));
    await expect(cue).toContainText(/Rule \S+, version \d+/);
    expect(await cue.locator("li").count(), "the measurements behind the cue").toBeGreaterThan(0);
  }
}

test("EXIT (M4): squat and push-up tracked, curl by demo and hand, summary, progress, adjustment; another member denied", async ({
  page,
  browser,
  baseURL,
}) => {
  test.setTimeout(480_000);
  expect(process.env.LLM_PROVIDER, "e2e must run the fake LLM provider").toBe("fake");
  const origin = new URL(baseURL!).origin;

  // 1. Sign up, onboard, generate a plan (fake provider) and start Monday's workout.
  await signUp(page);
  await onboard(page);
  await page.goto("/app/plan");
  await page.getByRole("button", { name: "Generate my plan" }).click();
  await expect(page.getByTestId("plan-version-label")).toHaveText("· version 1");
  const planHref = await page
    .getByTestId("plan-version")
    .first()
    .getByRole("link")
    .getAttribute("href");
  expect(planHref).toMatch(/^\/app\/plan\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: "Start Monday's workout", exact: true }).click();
  await expect(page).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}$/);
  const workoutUrl = page.url();
  await expect(runner(page)).toBeVisible();
  const planned = await runner(page)
    .getByTestId("runner-exercise")
    .evaluateAll((els) => els.map((el) => el.getAttribute("data-exercise-id")));
  expect(planned).toEqual(expect.arrayContaining([SQUAT, CURL, PUSH_UP, ...SKIPPED]));
  expect(planned.indexOf(PUSH_UP), "the push-up is the last exercise of the day").toBe(
    planned.length - 1,
  );

  // 2. Squat: 3D demo from the runner, then a tracked set on the shallow-squat feed.
  await watchDemo(page, SQUAT, { first: "Standing", total: "4.0", playing: "Descending" });
  // From here on, every request this page makes is watched (as in the M3 journey, after sign-up).
  const watchA = watchRequests(page, origin);
  await trackOneSet(page, watchA, SQUAT, SHALLOW_FEED_REPS, true);
  await logByHand(page, { stopAt: CURL }); // the squat's remaining sets, by hand

  // 3. Curl: the 3D demo, then every set logged by hand (live curl tracking is M5, ADR-0015).
  await watchDemo(page, CURL, { first: "Start", total: "5.0", playing: "Curling" });
  await expect(runner(page).getByTestId("manual-set")).toBeVisible();
  await logByHand(page, { stopAt: SKIPPED[0] });
  await logByHand(page, { stopAt: PUSH_UP, skip: SKIPPED });

  // Everything so far is on the server before the member changes browser.
  await expect(runner(page).getByTestId("save-status")).toHaveAttribute("data-pending", "0");
  const storageState = await page.context().storageState();
  const squatBodies = watchA.bodies;

  // 4. Push-up, in a second browser on the push-up feed (one fake-camera file per launch).
  const pushUpBrowser = await browser.browserType().launch({
    args: [...FAKE_MEDIA, `--use-file-for-fake-video-capture=${PUSH_UP_CAMERA_Y4M}`],
  });
  let summaryUrl = "";
  let secondSummaryUrl = "";
  let bodiesB: Watch["bodies"] = [];
  try {
    const context = await pushUpBrowser.newContext({
      ...devices["Desktop Chrome"],
      baseURL: baseURL!,
      storageState,
    });
    const b = await context.newPage();
    await b.goto(workoutUrl);
    const watchB = watchRequests(b, origin);
    await expect(runner(b)).toHaveAttribute("data-current-exercise", PUSH_UP);
    await expect(runner(b).getByTestId("camera-set")).toBeVisible(); // tracked: an analyzer exists
    await watchDemo(b, PUSH_UP, { first: "Top", total: "4.4", playing: "Lowering" });
    await trackOneSet(b, watchB, PUSH_UP, PUSH_UP_FEED_REPS, false);
    // grounded: every cue the live page recorded names a declared push-up rule and its numbers
    const live = (await b.evaluate(() => window.__fitpilotLiveEvents ?? [])) as SessionEvent[];
    for (const e of live) expect(e.exercise_id).toBe(PUSH_UP);
    for (const e of live.filter((x) => x.type === "feedback_shown")) {
      expect(e.rule_id).toMatch(/^push_up\./);
      expect(Object.keys(e.measurements).length).toBeGreaterThan(0);
    }
    await logByHand(b); // the push-up's other sets, by hand, up to the finish panel

    // 5. Complete, reload, and read the saved summary.
    await expect(runner(b).getByTestId("finish-panel")).toBeVisible();
    await expect(runner(b).getByTestId("save-status")).toHaveAttribute("data-pending", "0");
    await runner(b).getByRole("button", { name: "Complete workout" }).click();
    await expect(b).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}\/summary$/);
    summaryUrl = b.url();
    await b.reload();
    await expect(b.getByTestId("session-summary")).toBeVisible();

    const squat = sectionOf(b, SQUAT);
    await expect(squat).toHaveAttribute("data-tracked", "true");
    const squatTracked = squat.locator('[data-testid="summary-set"][data-source="tracked"]');
    await expect(squatTracked).toHaveCount(1);
    await expect(squatTracked).toContainText(`${SHALLOW_FEED_REPS} reps`);
    await expect(squat.locator('[data-testid="summary-set"][data-source="manual"]')).toHaveCount(2);
    expect(await squat.getByTestId("summary-cue").count()).toBeGreaterThan(0);
    await expectGroundedCues(b, SQUAT, "squat");
    await expect(squat.getByTestId("summary-tracking").locator("li").first()).toHaveAttribute(
      "data-reason",
      "no_person",
    );

    const pushUp = sectionOf(b, PUSH_UP);
    await expect(pushUp).toHaveAttribute("data-tracked", "true");
    const pushUpTracked = pushUp.locator('[data-testid="summary-set"][data-source="tracked"]');
    await expect(pushUpTracked).toHaveCount(1);
    await expect(pushUpTracked).toContainText(`${PUSH_UP_FEED_REPS} reps`);
    await expect(pushUpTracked).toContainText("felt 5 out of 10");
    await expect(pushUp.locator('[data-testid="summary-set"][data-source="manual"]')).toHaveCount(
      2,
    );
    await expectGroundedCues(b, PUSH_UP, "push_up"); // the full-depth feed usually shows none
    await expect(pushUp.getByTestId("summary-tracking").locator("li").first()).toHaveAttribute(
      "data-reason",
      "no_person",
    );

    // The curl: three manual sets.
    const curl = sectionOf(b, CURL);
    await expect(curl.getByTestId("summary-set")).toHaveCount(3);
    for (const set of await curl.getByTestId("summary-set").all()) {
      await expect(set).toHaveAttribute("data-source", "manual");
    }
    for (const id of SKIPPED) {
      await expect(sectionOf(b, id)).toHaveAttribute("data-status", "skipped");
    }

    // Only derived data left either browser: no frames, no landmarks.
    bodiesB = watchB.bodies;
    for (const req of [...squatBodies, ...bodiesB]) {
      expect(req.type).not.toMatch(/^(image|video)\//);
      expect(req.body).not.toMatch(/data:image|landmarks|"visibility"|"x"\s*:|"y"\s*:|"z"\s*:/);
    }
    expect(bodiesB.length).toBeGreaterThan(0);

    // 6. A second full workout of the same plan day, by hand, gives the adjustment rule its
    // second qualifying session (see the header comment).
    await b.goto("/app/plan");
    await b.getByRole("button", { name: "Start Monday's workout", exact: true }).click();
    await expect(b).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}$/);
    await expect(runner(b)).toBeVisible();
    await logByHand(b);
    await runner(b).getByRole("button", { name: "Complete workout" }).click();
    await expect(b).toHaveURL(/\/app\/workouts\/[0-9a-f-]{36}\/summary$/);
    secondSummaryUrl = b.url();
    expect(secondSummaryUrl).not.toBe(summaryUrl);

    // The progress view reports what was recorded across both workouts.
    await b.goto("/app/progress");
    await expect(visible(b, "stat-completed")).toHaveText("2");
    await expect(visible(b, "stat-active-days")).toHaveText("1");
    for (const id of [SQUAT, CURL, PUSH_UP]) {
      const row = visible(b, "exercise-progress").and(b.locator(`[data-exercise-id="${id}"]`));
      await expect(row.getByTestId("exercise-totals")).toContainText("Recorded in 2 workouts");
    }
    await expect(
      visible(b, "exercise-progress")
        .and(b.locator(`[data-exercise-id="${CURL}"]`))
        .getByTestId("exercise-totals"),
    ).toContainText("6 sets");
    // the tracked squat's cues are counted (from the saved session, not the live page)
    await expect(
      visible(b, "exercise-progress")
        .and(b.locator(`[data-exercise-id="${SQUAT}"]`))
        .getByTestId("exercise-cues"),
    ).toContainText("Cues shown");

    // The rules propose +1 rep for the curl only, citing exactly the two workouts. It is a
    // suggestion until stored, and then a proposal: the plan stays at version 1.
    const suggestions = visible(b, "suggestion");
    await expect(suggestions).toHaveCount(1);
    await expect(suggestions.first()).toHaveAttribute("data-exercise-id", CURL);
    await expect(suggestions.first()).toHaveAttribute("data-rule-id", "progress.two_full_sessions");
    const cited = suggestions.first().getByTestId("cited-session").getByRole("link");
    await expect(cited).toHaveCount(2);
    const hrefs = (
      await cited.evaluateAll((els) => els.map((el) => el.getAttribute("href")))
    ).sort();
    expect(hrefs).toEqual(
      [new URL(summaryUrl).pathname, new URL(secondSummaryUrl).pathname].sort(),
    );
    await b.getByRole("button", { name: "Review these changes" }).click();
    await expect(visible(b, "propose-done")).toContainText("Your plan is unchanged");
    const pending = visible(b, "pending-proposal");
    await expect(pending).toHaveCount(1);
    await expect(pending).toHaveAttribute("data-plan-source", "adjustment_rule");
    await expect(visible(b, "pending-adjustments").getByTestId("cited-session")).toHaveCount(2);
    await b.goto("/app/plan");
    await expect(b.getByTestId("plan-version-label")).toHaveText("· version 1");
    await context.close();
  } finally {
    await pushUpBrowser.close();
  }

  // 7. A second member finds none of it.
  const other = await browser.newContext();
  try {
    const o = await other.newPage();
    await signUp(o);
    for (const url of [summaryUrl, secondSummaryUrl, workoutUrl, planHref!]) {
      await o.goto(url);
      await expect(o.getByText(NOT_FOUND)).toBeVisible();
      for (const id of ["session-summary", "workout-runner", "plan-view"]) {
        await expect(o.getByTestId(id)).toHaveCount(0);
      }
    }
    await o.goto("/app/progress");
    await expect(visible(o, "no-sessions")).toBeVisible();
    await expect(visible(o, "no-exercises")).toBeVisible();
    await expect(visible(o, "no-suggestions")).toBeVisible();
    await expect(visible(o, "suggestion")).toHaveCount(0);
    await expect(visible(o, "pending-proposal")).toHaveCount(0);
  } finally {
    await other.close();
  }

  // The owner still sees it.
  await page.goto(summaryUrl);
  await expect(page.getByTestId("session-summary")).toBeVisible();
});
