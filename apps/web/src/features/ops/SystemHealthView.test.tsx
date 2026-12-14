// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { healthFixture } from "./fixture";
import { SystemHealthView } from "./SystemHealthView";

afterEach(cleanup);

const table = (name: string) => screen.getByRole("table", { name });
const rowOf = (t: HTMLElement, header: string) =>
  within(t).getByRole("rowheader", { name: header }).closest("tr") as HTMLTableRowElement;
const cells = (row: HTMLTableRowElement) =>
  within(row)
    .getAllByRole("cell")
    .map((c) => c.textContent);

describe("SystemHealthView", () => {
  it("shows status, version and uptime", () => {
    render(<SystemHealthView health={healthFixture()} />);
    expect(screen.getByTestId("readiness").textContent).toBe("Ready");
    expect(screen.getByText("0.1.0 (test)")).toBeTruthy();
    expect(screen.getByText("2 h 30 min")).toBeTruthy();
  });

  it("names why the API is not ready", () => {
    render(
      <SystemHealthView
        health={healthFixture({
          readiness: { status: "not_ready", reason: "migrations_not_at_head" },
        })}
      />,
    );
    expect(screen.getByTestId("readiness").textContent).toBe("Not ready: migrations not at head");
  });

  it("renders request totals and per-route rows with route templates", () => {
    render(<SystemHealthView health={healthFixture()} />);
    const totals = table("API requests");
    expect(cells(rowOf(totals, "Server errors (5xx)"))).toEqual(["1 (8%)", "1 (8%)"]);
    expect(cells(rowOf(totals, "95th percentile latency"))).toEqual(["300 ms", "300 ms"]);
    const routes = table("Requests per route, last 60 min");
    const row = rowOf(routes, "GET /api/v1/workout-sessions/{session_id}");
    expect(cells(row)).toEqual(["9", "2", "0", "20 ms", "50 ms"]);
  });

  it("renders AI calls with failures by reason, tokens and cost", () => {
    render(<SystemHealthView health={healthFixture()} />);
    const totals = table("Model calls");
    expect(cells(rowOf(totals, "Failures by reason"))[0]).toBe("invalid output 1");
    expect(cells(rowOf(totals, "Estimated cost (list price)"))[0]).toBe("$0.00117");
    const plans = rowOf(table("Model calls per feature, last 60 min"), "plans");
    expect(cells(plans)).toEqual([
      "3",
      "1",
      "invalid output 1",
      "1.5 s",
      "2.0 s",
      "4200",
      "$0.00117",
    ]);
  });

  it("renders tracking reliability per exercise and reason", () => {
    render(<SystemHealthView health={healthFixture()} />);
    expect(cells(rowOf(table("Tracked workouts"), "Had unreliable tracking"))).toEqual(["1 (50%)"]);
    expect(cells(rowOf(table("Why tracking was unreliable"), "low light"))).toEqual(["2", "4.0 s"]);
    const squat = rowOf(table("Tracking per exercise"), "bodyweight_squat");
    expect(cells(squat)).toEqual(["2", "1", "50%", "4.0 s", "0.82"]);
  });

  it("says so when there is nothing to show", () => {
    const empty = healthFixture();
    empty.http.window = { ...empty.http.window, requests: 0, routes: [] };
    empty.llm.window = { ...empty.llm.window, calls: 0, features: [] };
    empty.tracking = { ...empty.tracking, reasons: [], exercises: [] };
    render(<SystemHealthView health={empty} />);
    expect(screen.getByText("No requests in the last 60 minutes.")).toBeTruthy();
    expect(screen.getByText("No model calls in the last 60 minutes.")).toBeTruthy();
    expect(screen.getByText("No workout used the camera in this period.")).toBeTruthy();
    expect(screen.getByText("None in the last finished period.")).toBeTruthy();
    expect(screen.queryByRole("table", { name: "Why tracking was unreliable" })).toBeNull();
  });

  it("keeps tables accessible: captions, header scopes, focusable scroll regions", () => {
    render(
      <SystemHealthView
        health={healthFixture({
          privacy: { window_s: 3600, last_window_counts: { "coach.not_answered": 2 } },
        })}
      />,
    );
    const tables = screen.getAllByRole("table");
    expect(tables.length).toBe(8);
    for (const t of tables) {
      expect(t.querySelector("caption")?.textContent).toBeTruthy();
      for (const th of t.querySelectorAll("thead th")) expect(th.getAttribute("scope")).toBe("col");
      for (const th of t.querySelectorAll("tbody th")) expect(th.getAttribute("scope")).toBe("row");
      const region = t.parentElement!;
      expect(region.getAttribute("role")).toBe("region");
      expect(region.getAttribute("tabindex")).toBe("0");
    }
    // one h2 per section, in order
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Requests",
      "AI generation",
      "Pose tracking",
      "Health-topic counts",
    ]);
    expect(cells(rowOf(table("Last finished period"), "coach.not answered"))).toEqual(["2"]);
  });
});
