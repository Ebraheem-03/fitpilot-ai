// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const deleteAccountAction = vi.fn<(confirm: string) => Promise<{ ok: boolean }>>();
const signOut = vi.fn<() => Promise<void>>();
const discardOutbox = vi.fn<(userId: string) => Promise<void>>();
const clearAllStoredProgress = vi.fn<(userId: string) => void>();
vi.mock("./actions", () => ({ deleteAccountAction: (c: string) => deleteAccountAction(c) }));
vi.mock("../auth/actions", () => ({ signOut: () => signOut() }));
vi.mock("../workouts/outbox/browser", () => ({ discardOutbox: (u: string) => discardOutbox(u) }));
vi.mock("../workouts/useStoredProgress", () => ({
  clearAllStoredProgress: (u: string) => clearAllStoredProgress(u),
}));

const { AccountData } = await import("./AccountData");
const USER = "11111111-1111-4111-8111-111111111111";

beforeEach(() => {
  deleteAccountAction.mockReset();
  signOut.mockReset().mockResolvedValue(undefined);
  discardOutbox.mockReset().mockResolvedValue(undefined);
  clearAllStoredProgress.mockReset();
});
afterEach(cleanup);

describe("AccountData", () => {
  it("offers the export as a same-origin download", () => {
    render(<AccountData userId={USER} />);
    const link = screen.getByRole("link", { name: "Download my data" });
    expect(link.getAttribute("href")).toBe("/app/profile/export");
    expect(link.hasAttribute("download")).toBe(true);
  });

  it("deletes only after DELETE is typed exactly, then clears the device and signs out", async () => {
    const user = userEvent.setup();
    deleteAccountAction.mockResolvedValue({ ok: true });
    render(<AccountData userId={USER} />);
    await user.click(screen.getByRole("button", { name: "Delete my account" }));

    const dialog = screen.getByRole("alertdialog", { name: "Delete your account?" });
    const input = screen.getByLabelText("Type DELETE");
    expect(document.activeElement).toBe(input);
    const confirm = () =>
      screen
        .getAllByRole("button", { name: "Delete my account" })
        .find((b) => dialog.contains(b)) as HTMLButtonElement;

    await user.type(input, "delete");
    expect(confirm().disabled).toBe(true);
    await user.keyboard("{Enter}");
    expect(deleteAccountAction).not.toHaveBeenCalled();

    await user.clear(input);
    await user.type(input, "DELETE");
    expect(confirm().disabled).toBe(false);
    await user.click(confirm());

    expect(deleteAccountAction).toHaveBeenCalledWith("DELETE");
    expect(discardOutbox).toHaveBeenCalledWith(USER);
    expect(clearAllStoredProgress).toHaveBeenCalledWith(USER);
    expect(signOut).toHaveBeenCalledTimes(1);
  });

  it("keeps the member signed in and says so when deletion fails", async () => {
    const user = userEvent.setup();
    deleteAccountAction.mockResolvedValue({ ok: false });
    render(<AccountData userId={USER} />);
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    await user.type(screen.getByLabelText("Type DELETE"), "DELETE{Enter}");
    expect((await screen.findByRole("alert")).textContent).toMatch(/Nothing was removed/);
    expect(signOut).not.toHaveBeenCalled();
    expect(discardOutbox).not.toHaveBeenCalled();
  });

  it("can be cancelled with the keyboard and returns focus", async () => {
    const user = userEvent.setup();
    render(<AccountData userId={USER} />);
    const opener = screen.getByRole("button", { name: "Delete my account" });
    await user.click(opener);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect(deleteAccountAction).not.toHaveBeenCalled();
  });
});
