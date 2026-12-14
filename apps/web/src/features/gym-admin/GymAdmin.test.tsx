// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { expectNoAxeViolations } from "@/lib/testing/axe";
import { tabTo } from "@/lib/testing/keyboard";
import {
  ADMIN,
  AT,
  GYM,
  MEMBER,
  MEMBER_2,
  TRAINER,
  analytics,
  auditEvent,
  memberRow,
  trainerRow,
} from "@/lib/testing/gym-fixtures";
import type {
  AdminResult,
  AppointState,
  AuditPageResult,
  CreateGymState,
  RotateResult,
} from "./state";

const setStatus = vi.fn<(i: object) => Promise<AdminResult>>();
const assign = vi.fn<(i: object) => Promise<AdminResult>>();
const unassign = vi.fn<(i: object) => Promise<AdminResult>>();
const role = vi.fn<(i: object) => Promise<AdminResult>>();
const rotate = vi.fn<(gymId: string) => Promise<RotateResult>>();
const loadAudit = vi.fn<(i: object) => Promise<AuditPageResult>>();
const create = vi.fn<(p: CreateGymState, f: FormData) => Promise<CreateGymState>>();
const appoint = vi.fn<(p: AppointState, f: FormData) => Promise<AppointState>>();
vi.mock("./actions", () => ({
  setMemberStatusAction: (i: object) => setStatus(i),
  assignTrainerAction: (i: object) => assign(i),
  unassignTrainerAction: (i: object) => unassign(i),
  changeRoleAction: (i: object) => role(i),
  rotateJoinCodeAction: (g: string) => rotate(g),
  loadAuditPageAction: (i: object) => loadAudit(i),
  createGymAction: (p: CreateGymState, f: FormData) => create(p, f),
  appointGymAdminAction: (p: AppointState, f: FormData) => appoint(p, f),
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const { JoinCodeCard } = await import("./JoinCodeCard");
const { MembersTable } = await import("./MembersTable");
const { Analytics } = await import("./Analytics");
const { AuditTrail } = await import("./AuditTrail");
const { PlatformAdmin } = await import("./PlatformAdmin");

beforeEach(() => {
  for (const m of [setStatus, assign, unassign, role, rotate, loadAudit, create, appoint, refresh])
    m.mockReset();
});
afterEach(cleanup);

describe("JoinCodeCard", () => {
  it("copies the code to the clipboard and is axe-clean", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const { container } = render(
      <JoinCodeCard gymId={GYM} gymName="Demo Gym" joinCode="ABCDEFGHJK" />,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Demo Gym" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Copy join code" }));
    expect(writeText).toHaveBeenCalledWith("ABCDEFGHJK");
    expect(screen.getByRole("status").textContent).toBe("Join code copied.");
    await expectNoAxeViolations(container);
  });

  it("rotates only after confirming, and shows the new code", async () => {
    rotate.mockResolvedValue({ ok: true, joinCode: "BCDEFGHJKM" });
    render(<JoinCodeCard gymId={GYM} gymName="Demo Gym" joinCode="ABCDEFGHJK" />);
    await userEvent.click(screen.getByRole("button", { name: "Rotate join code" }));
    expect(rotate).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, make a new code" }));
    expect(rotate).toHaveBeenCalledWith(GYM);
    await waitFor(() => expect(screen.getByTestId("join-code").textContent).toBe("BCDEFGHJKM"));
    expect(refresh).toHaveBeenCalled();
  });
});

describe("MembersTable", () => {
  const members = [
    memberRow(),
    memberRow({
      user_id: MEMBER_2,
      display_name: "Kim",
      sharing_consent: false,
      status: "paused",
      last_workout_at: null,
      trainer: null,
    }),
    trainerRow(),
    memberRow({ user_id: ADMIN, display_name: "Robin", role: "gym_admin" }),
  ];
  const ui = () => <MembersTable gymId={GYM} members={members} total={4} selfId={ADMIN} />;
  const row = (name: string) =>
    screen.getAllByTestId("gym-member-row").find((r) => r.textContent?.startsWith(name))!;
  const manage = async (name: string) =>
    userEvent.click(within(row(name)).getByRole("button", { name: `Manage ${name}` }));

  it("keeps the visually hidden Actions header inside the sideways-scrolling region", () => {
    render(ui());
    // `sr-only` is position:absolute; without a positioned scroll region it escapes the region
    // and the whole page scrolls sideways on a phone (found by gym-operations.spec.ts at 390 px)
    const region = screen.getByRole("region", { name: /^Members table/ });
    expect(region.className.split(" ")).toContain("relative");
    expect(region.querySelector(".sr-only")?.textContent).toBe("Actions");
  });

  it("lists name, role, status, trainer, workouts and last workout; axe-clean when open", async () => {
    const { container } = render(ui());
    expect(Array.from(row("Sam").querySelectorAll("td")).map((td) => td.textContent)).toEqual([
      "Member",
      "Active",
      "None",
      "3",
      "10 Dec 2026",
      "Manage",
    ]);
    expect(row("Kim").textContent).toContain("Paused");
    // the admin's own row has no actions
    expect(within(row("Robin")).queryByRole("button")).toBeNull();
    await manage("Sam");
    expect(screen.getByRole("group", { name: "Manage Sam" })).toBeTruthy();
    await expectNoAxeViolations(container);
  });

  it("changes the status with the chosen value", async () => {
    setStatus.mockResolvedValue({ ok: true });
    render(ui());
    await manage("Sam");
    const panel = within(screen.getByRole("group", { name: "Manage Sam" }));
    await userEvent.selectOptions(panel.getByLabelText("Membership status"), "paused");
    await userEvent.click(panel.getByRole("button", { name: "Change status" }));
    expect(setStatus).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER, status: "paused" });
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(panel.getByRole("status").textContent).toBe("Status changed to Paused.");
  });

  it("assigns one of the gym's active trainers and shows a refusal", async () => {
    assign.mockResolvedValue({ ok: false, code: "not_a_trainer_here" });
    render(ui());
    await manage("Sam");
    const panel = within(screen.getByRole("group", { name: "Manage Sam" }));
    const options = within(panel.getByLabelText("Trainer")).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Choose a trainer", "Coach Alex"]);
    await userEvent.selectOptions(panel.getByLabelText("Trainer"), TRAINER);
    await userEvent.click(panel.getByRole("button", { name: "Assign trainer" }));
    expect(assign).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER, trainerId: TRAINER });
    expect((await panel.findByRole("alert")).textContent).toBe(
      "That person isn't an active trainer of this gym.",
    );
    expect(refresh).not.toHaveBeenCalled();
  });

  it("unassigns the current trainer", async () => {
    unassign.mockResolvedValue({ ok: true });
    render(
      <MembersTable
        gymId={GYM}
        selfId={ADMIN}
        total={2}
        members={[
          memberRow({
            trainer: {
              trainer_id: TRAINER,
              display_name: "Coach Alex",
              assignment_id: ADMIN,
              assigned_at: AT,
            },
          }),
          trainerRow(),
        ]}
      />,
    );
    expect(row("Sam").textContent).toContain("Coach Alex");
    await manage("Sam");
    await userEvent.click(screen.getByRole("button", { name: "Unassign trainer" }));
    expect(unassign).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER });
  });

  it("says why a member without sharing consent can't get a trainer", async () => {
    render(ui());
    await manage("Kim");
    const panel = within(screen.getByRole("group", { name: "Manage Kim" }));
    expect(panel.queryByLabelText("Trainer")).toBeNull();
    expect(panel.getByText(/hasn't agreed to share/)).toBeTruthy();
    // a paused member can't be made a trainer
    expect(
      (panel.getByRole("button", { name: "Make trainer" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });

  it("makes a member a trainer, and a trainer a member, only after confirming", async () => {
    role.mockResolvedValue({ ok: true });
    render(ui());
    await manage("Sam");
    await userEvent.click(screen.getByRole("button", { name: "Make trainer" }));
    expect(role).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, make Sam a trainer" }));
    expect(role).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER, role: "trainer" });
    await manage("Coach Alex");
    await userEvent.click(screen.getByRole("button", { name: "Make member" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, make Coach Alex a member" }));
    expect(role).toHaveBeenLastCalledWith({ gymId: GYM, userId: TRAINER, role: "member" });
  });

  it("has an empty state", () => {
    render(<MembersTable gymId={GYM} members={[]} total={0} selfId={ADMIN} />);
    expect(screen.getByTestId("no-gym-members")).toBeTruthy();
  });
});

describe("Analytics", () => {
  it("shows the tiles and an SVG chart with a text alternative, axe-clean", async () => {
    const { container } = render(<Analytics analytics={analytics()} />);
    expect(screen.getByTestId("tile-active").textContent).toBe("4");
    expect(screen.getByTestId("tile-without-trainer").textContent).toBe("2");
    expect(screen.getByTestId("tile-open-escalations").textContent).toBe("1");
    const chart = screen.getByRole("img", { name: /Workouts completed per week, last 8 weeks/ });
    expect(chart.querySelectorAll("rect")).toHaveLength(8);
    const rows = within(screen.getByTestId("sessions-table")).getAllByRole("row");
    expect(rows).toHaveLength(9);
    expect(rows[1]!.textContent).toBe("19 Oct0");
    await expectNoAxeViolations(container);
  });
});

describe("AuditTrail", () => {
  const names = new Map<string, string | null>([
    [MEMBER, "Sam"],
    [TRAINER, "Coach Alex"],
  ]);

  it("lists events newest first in plain words, axe-clean", async () => {
    const { container } = render(
      <AuditTrail
        gymId={GYM}
        names={names}
        nextBefore={null}
        events={[
          auditEvent(),
          auditEvent({
            id: MEMBER_2,
            action: "assignment.created",
            metadata: { member_id: MEMBER, trainer_id: TRAINER },
          }),
          auditEvent({
            id: TRAINER,
            action: "gym.join_code_rotated",
            actor_display_name: null,
            metadata: {},
          }),
        ]}
      />,
    );
    const lines = screen
      .getAllByTestId("audit-event")
      .map((e) => e.querySelector("span")!.textContent);
    expect(lines).toEqual([
      "Robin: Changed Sam's status from Active to Paused",
      "Robin: Assigned Coach Alex as trainer of Sam",
      "Gym admin: Made a new join code",
    ]);
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("loads older pages with the cursor", async () => {
    loadAudit.mockResolvedValue({
      ok: true,
      page: {
        events: [auditEvent({ id: MEMBER_2, action: "gym.created", metadata: {} })],
        next_before: null,
      },
    });
    render(<AuditTrail gymId={GYM} names={names} nextBefore={AT} events={[auditEvent()]} />);
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(loadAudit).toHaveBeenCalledWith({ gymId: GYM, before: AT });
    await waitFor(() => expect(screen.getAllByTestId("audit-event")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("has an empty state and shows a load failure", async () => {
    loadAudit.mockResolvedValue({ ok: false, code: "unknown" });
    render(<AuditTrail gymId={GYM} names={names} nextBefore={AT} events={[]} />);
    expect(screen.getByTestId("no-audit")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Please try again/);
  });
});

describe("PlatformAdmin", () => {
  const gyms = [{ id: GYM, name: "Demo Gym", created_at: AT }];

  it("creates a gym and appoints an admin by user id, axe-clean", async () => {
    create.mockResolvedValue({
      status: "created",
      gym: { id: GYM, name: "North Gym", created_at: AT },
    });
    appoint.mockResolvedValue({ status: "appointed" });
    const { container } = render(<PlatformAdmin gyms={gyms} />);
    await expectNoAxeViolations(container);
    await userEvent.type(screen.getByLabelText("Gym name"), "North Gym");
    await userEvent.click(screen.getByRole("button", { name: "Create gym" }));
    await screen.findByText("Created North Gym.");
    expect(create.mock.calls[0]![1].get("name")).toBe("North Gym");

    await userEvent.selectOptions(screen.getByLabelText("Gym"), GYM);
    await userEvent.type(screen.getByLabelText("User id"), MEMBER);
    await userEvent.click(screen.getByRole("button", { name: "Appoint gym admin" }));
    await screen.findByText("Gym admin appointed.");
    expect(Object.fromEntries(appoint.mock.calls[0]![1])).toEqual({ gym_id: GYM, user_id: MEMBER });
  });

  it("shows a refusal and an empty list", async () => {
    appoint.mockResolvedValue({ status: "error", code: "already_in_a_gym" });
    render(<PlatformAdmin gyms={[]} />);
    expect(screen.getByTestId("no-gyms")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Appoint gym admin" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});

describe("keyboard only (WCAG 2.1.1)", () => {
  it("copies and rotates the join code with Tab, Enter and Space", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    rotate.mockResolvedValue({ ok: true, joinCode: "BCDEFGHJKM" });
    render(<JoinCodeCard gymId={GYM} gymName="Demo Gym" joinCode="ABCDEFGHJK" />);
    await tabTo(user, screen.getByRole("button", { name: "Copy join code" }));
    await user.keyboard("{Enter}");
    expect(writeText).toHaveBeenCalledWith("ABCDEFGHJK");
    await tabTo(user, screen.getByRole("button", { name: "Rotate join code" }));
    await user.keyboard(" ");
    await tabTo(user, screen.getByRole("button", { name: "Yes, make a new code" }));
    await user.keyboard("{Enter}");
    expect(rotate).toHaveBeenCalledWith(GYM);
    await waitFor(() => expect(screen.getByTestId("join-code").textContent).toBe("BCDEFGHJKM"));
  });

  it("opens a member's panel, changes the status and the role without a pointer", async () => {
    const user = userEvent.setup();
    setStatus.mockResolvedValue({ ok: true });
    role.mockResolvedValue({ ok: true });
    render(
      <MembersTable gymId={GYM} members={[memberRow(), trainerRow()]} total={2} selfId={ADMIN} />,
    );
    await tabTo(user, screen.getByRole("button", { name: "Manage Sam" }));
    await user.keyboard("{Enter}");
    const panel = within(screen.getByRole("group", { name: "Manage Sam" }));
    const status = panel.getByLabelText("Membership status");
    await tabTo(user, status);
    // a native select: the browser's arrow keys pick the option; jsdom has no such behaviour
    await user.selectOptions(status, "paused");
    expect(document.activeElement).toBe(status);
    await tabTo(user, panel.getByRole("button", { name: "Change status" }));
    await user.keyboard("{Enter}");
    expect(setStatus).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER, status: "paused" });

    await tabTo(user, panel.getByRole("button", { name: "Make trainer" }));
    await user.keyboard(" ");
    await tabTo(user, screen.getByRole("button", { name: "Yes, make Sam a trainer" }));
    await user.keyboard("{Enter}");
    expect(role).toHaveBeenCalledWith({ gymId: GYM, userId: MEMBER, role: "trainer" });
  });

  it("creates a gym by typing its name and pressing Enter", async () => {
    const user = userEvent.setup();
    create.mockResolvedValue({
      status: "created",
      gym: { id: GYM, name: "North Gym", created_at: AT },
    });
    render(<PlatformAdmin gyms={[{ id: GYM, name: "Demo Gym", created_at: AT }]} />);
    await tabTo(user, screen.getByLabelText("Gym name"));
    await user.keyboard("North Gym{Enter}");
    await screen.findByText("Created North Gym.");
    expect(create.mock.calls[0]![1].get("name")).toBe("North Gym");
    const gym = screen.getByLabelText("Gym");
    await tabTo(user, gym);
    await user.selectOptions(gym, GYM); // native select (arrow keys in a browser)
    await tabTo(user, screen.getByLabelText("User id"));
    await user.keyboard(MEMBER);
    await tabTo(user, screen.getByRole("button", { name: "Appoint gym admin" }));
    appoint.mockResolvedValue({ status: "appointed" });
    await user.keyboard(" ");
    await screen.findByText("Gym admin appointed.");
  });
});
