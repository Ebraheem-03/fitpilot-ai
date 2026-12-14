// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Role } from "@/lib/api-types";
import { AppNav } from "./AppNav";

vi.mock("next/navigation", () => ({ usePathname: () => "/app/profile" }));

afterEach(cleanup);

function links(role: Role) {
  render(<AppNav role={role} />);
  const nav = screen.getByRole("navigation", { name: "Main" });
  return within(nav)
    .getAllByRole("link")
    .map((a) => a.textContent);
}

const BASE = ["Home", "Plan", "Workouts", "Exercises", "Nutrition", "Progress", "Profile"];

describe("AppNav", () => {
  it.each<[Role, string[]]>([
    ["member", [...BASE, "Gym"]],
    ["trainer", [...BASE, "Gym", "My members"]],
    ["gym_admin", [...BASE, "Gym admin"]],
    ["platform_admin", [...BASE, "Admin"]],
  ])("%s sees %j", (role, expected) => {
    expect(links(role)).toEqual(expected);
  });

  it("marks the current page for assistive tech", () => {
    render(<AppNav role="member" />);
    expect(screen.getByRole("link", { name: "Profile" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Home" }).getAttribute("aria-current")).toBeNull();
  });

  it("points each role's own link at its page", () => {
    render(<AppNav role="trainer" />);
    expect(screen.getByRole("link", { name: "My members" }).getAttribute("href")).toBe(
      "/app/trainer",
    );
    expect(screen.getByRole("link", { name: "Gym" }).getAttribute("href")).toBe("/app/gym");
    cleanup();
    render(<AppNav role="platform_admin" />);
    expect(screen.getByRole("link", { name: "Admin" }).getAttribute("href")).toBe("/app/admin");
    expect(screen.queryByRole("link", { name: "My members" })).toBeNull();
  });
});
