import type { Page } from "@playwright/test";

type Logged = { method: string; url: string; live: boolean };

/**
 * Logs, inside the page, every non-GET fetch (server actions included) at the moment it is
 * initiated, with whether a camera stream was live then (any <video> with a srcObject).
 * Playwright only learns about a request after the fact, so on its own it cannot tell a request
 * sent just before the camera stopped from the upload the outbox starts the instant the camera is
 * off (ADR-0011 section 2). Call before pressing Start; read with `nonGetWhileLive` after Stop.
 */
export async function logNonGetRequests(page: Page): Promise<void> {
  await page.evaluate(() => {
    const w = window as unknown as { __nonGet?: Logged[] };
    w.__nonGet = [];
    if ((window.fetch as { __logged?: boolean }).__logged) return;
    const original = window.fetch;
    const logged = function (input: RequestInfo | URL, init?: RequestInit) {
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
}

/** Non-GET requests that were initiated while a camera stream was live (must be empty). */
export async function nonGetWhileLive(page: Page): Promise<Logged[]> {
  const all = await page.evaluate(
    () => (window as unknown as { __nonGet?: Logged[] }).__nonGet ?? [],
  );
  return all.filter((r) => r.live);
}
