// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const deletePreferencesAction = vi.fn<() => Promise<{ ok: boolean }>>();
vi.mock("./actions", () => ({ deletePreferencesAction: () => deletePreferencesAction() }));

const { DeletePreferences } = await import("./DeletePreferences");

beforeEach(() => {
  deletePreferencesAction.mockReset();
});
afterEach(cleanup);

describe("DeletePreferences", () => {
  it("asks first, focuses Cancel, and deletes on confirm", async () => {
    const user = userEvent.setup();
    deletePreferencesAction.mockResolvedValue({ ok: true });
    render(<DeletePreferences />);
    await user.click(screen.getByRole("button", { name: "Delete my food preferences" }));
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(deletePreferencesAction).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("cancel deletes nothing", async () => {
    const user = userEvent.setup();
    render(<DeletePreferences />);
    await user.click(screen.getByRole("button", { name: "Delete my food preferences" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(deletePreferencesAction).not.toHaveBeenCalled();
  });

  it("says so when it fails", async () => {
    const user = userEvent.setup();
    deletePreferencesAction.mockResolvedValue({ ok: false });
    render(<DeletePreferences />);
    await user.click(screen.getByRole("button", { name: "Delete my food preferences" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/couldn't delete/);
  });
});
