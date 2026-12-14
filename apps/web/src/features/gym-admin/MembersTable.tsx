"use client";

import { MEMBERSHIP_STATUSES, type AdminMemberRow } from "@fitpilot/exercise-contracts";
import { useRouter } from "next/navigation";
import { Fragment, useId, useState } from "react";
import {
  MEMBERSHIP_STATUS_LABELS,
  ROLE_LABELS,
  formatDate,
  nameOrFallback,
} from "@/lib/gym-labels";
import {
  assignTrainerAction,
  changeRoleAction,
  setMemberStatusAction,
  unassignTrainerAction,
} from "./actions";
import { type AdminResult, message } from "./state";

const button =
  "rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface disabled:opacity-50";
const select = "rounded-md border border-border bg-background px-2 py-1.5 text-sm";

/**
 * The gym's members (FR-11): membership facts and engagement counts only. Each row opens a panel
 * to change the status, assign or unassign a trainer and make a member a trainer (or back).
 * On a phone the table scrolls sideways inside a focusable region.
 */
export function MembersTable({
  gymId,
  members,
  total,
  selfId,
}: {
  gymId: string;
  members: AdminMemberRow[];
  total: number;
  /** the signed-in admin: their own row has no actions */
  selfId: string;
}) {
  const [openId, setOpenId] = useState<string | null>(null);
  const trainers = members.filter((m) => m.role === "trainer" && m.status === "active");
  return (
    <section aria-labelledby="gym-members-heading" className="flex flex-col gap-2">
      <h2 id="gym-members-heading" className="text-lg font-semibold">
        Members{" "}
        <span className="font-normal text-muted">
          ({members.length < total ? `first ${members.length} of ${total}` : total})
        </span>
      </h2>
      {members.length === 0 ? (
        <p
          data-testid="no-gym-members"
          className="rounded-xl border border-dashed border-border p-5"
        >
          Nobody has joined yet. Share the join code above.
        </p>
      ) : (
        <div
          role="region"
          aria-label="Members table (scrolls sideways on small screens)"
          tabIndex={0}
          // relative: the containing block of the sr-only "Actions" header, so it scrolls with
          // the table instead of widening the page on a phone
          className="relative overflow-x-auto rounded-xl border border-border"
        >
          <table className="w-full text-left text-sm" data-testid="gym-members">
            <thead className="bg-surface text-muted">
              <tr>
                {["Name", "Role", "Status", "Trainer", "Workouts (30 days)", "Last workout"].map(
                  (h) => (
                    <th key={h} scope="col" className="px-3 py-2 font-medium whitespace-nowrap">
                      {h}
                    </th>
                  ),
                )}
                <th scope="col" className="px-3 py-2 font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {members.map((m) => {
                const name = nameOrFallback(m.display_name);
                const open = openId === m.user_id;
                const editable =
                  m.user_id !== selfId && (m.role === "member" || m.role === "trainer");
                return (
                  <Fragment key={m.user_id}>
                    <tr data-testid="gym-member-row" data-user-id={m.user_id}>
                      <th scope="row" className="px-3 py-2 font-medium">
                        {name}
                      </th>
                      <td className="px-3 py-2">{ROLE_LABELS[m.role]}</td>
                      <td className="px-3 py-2">{MEMBERSHIP_STATUS_LABELS[m.status]}</td>
                      <td className="px-3 py-2">
                        {m.trainer
                          ? nameOrFallback(m.trainer.display_name)
                          : m.role === "member"
                            ? "None"
                            : "—"}
                      </td>
                      <td className="px-3 py-2">{m.sessions_last_30_days}</td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        {m.last_workout_at ? formatDate(m.last_workout_at) : "None yet"}
                      </td>
                      <td className="px-3 py-2">
                        {editable && (
                          <button
                            type="button"
                            className={button}
                            aria-label={`Manage ${name}`}
                            aria-expanded={open}
                            aria-controls={`manage-${m.user_id}`}
                            onClick={() => setOpenId(open ? null : m.user_id)}
                          >
                            Manage
                          </button>
                        )}
                      </td>
                    </tr>
                    {editable && open && (
                      <tr id={`manage-${m.user_id}`}>
                        <td colSpan={7} className="bg-surface px-3 py-3">
                          <MemberActions gymId={gymId} member={m} name={name} trainers={trainers} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function MemberActions({
  gymId,
  member,
  name,
  trainers,
}: {
  gymId: string;
  member: AdminMemberRow;
  name: string;
  trainers: AdminMemberRow[];
}) {
  const router = useRouter();
  const id = useId();
  const [status, setStatus] = useState<string>(member.status);
  const [trainerId, setTrainerId] = useState(member.trainer?.trainer_id ?? "");
  const [confirmRole, setConfirmRole] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const toRole = member.role === "trainer" ? "member" : "trainer";

  async function act(fn: () => Promise<AdminResult>, success: string) {
    setBusy(true);
    setError(null);
    setDone(null);
    const result = await fn().catch((): AdminResult => ({ ok: false, code: "unknown" }));
    setBusy(false);
    setConfirmRole(false);
    if (result.ok) {
      setDone(success);
      router.refresh();
    } else setError(message(result.code));
  }

  return (
    <div
      className="flex flex-col gap-3"
      role="group"
      aria-label={`Manage ${name}`}
      data-testid="member-actions"
    >
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-status`} className="text-sm font-medium">
            Membership status
          </label>
          <select
            id={`${id}-status`}
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className={select}
          >
            {MEMBERSHIP_STATUSES.map((s) => (
              <option key={s} value={s}>
                {MEMBERSHIP_STATUS_LABELS[s]}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className={button}
          disabled={busy || status === member.status}
          onClick={() =>
            void act(
              () => setMemberStatusAction({ gymId, userId: member.user_id, status }),
              `Status changed to ${MEMBERSHIP_STATUS_LABELS[status as AdminMemberRow["status"]]}.`,
            )
          }
        >
          Change status
        </button>
      </div>

      {member.role === "member" &&
        (member.sharing_consent ? (
          <div className="flex flex-wrap items-end gap-2">
            <div className="flex flex-col gap-1">
              <label htmlFor={`${id}-trainer`} className="text-sm font-medium">
                Trainer
              </label>
              <select
                id={`${id}-trainer`}
                value={trainerId}
                onChange={(e) => setTrainerId(e.target.value)}
                className={select}
              >
                <option value="" disabled>
                  {trainers.length ? "Choose a trainer" : "No active trainers"}
                </option>
                {trainers.map((t) => (
                  <option key={t.user_id} value={t.user_id}>
                    {nameOrFallback(t.display_name)}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className={button}
              disabled={busy || !trainerId || trainerId === member.trainer?.trainer_id}
              onClick={() =>
                void act(
                  () => assignTrainerAction({ gymId, userId: member.user_id, trainerId }),
                  "Trainer assigned.",
                )
              }
            >
              Assign trainer
            </button>
            {member.trainer && (
              <button
                type="button"
                className={button}
                disabled={busy}
                onClick={() =>
                  void act(
                    () => unassignTrainerAction({ gymId, userId: member.user_id }),
                    "Trainer unassigned.",
                  )
                }
              >
                Unassign trainer
              </button>
            )}
          </div>
        ) : (
          <p className="text-sm">
            {name} hasn&apos;t agreed to share their training with the gym&apos;s trainers, so no
            trainer can be assigned.
          </p>
        ))}

      <div className="flex flex-wrap items-center gap-2">
        {confirmRole ? (
          <>
            <p className="w-full text-sm" id={`${id}-role-warning`}>
              {toRole === "trainer"
                ? `${name} will be able to see the training of members assigned to them.`
                : `${name} stops being a trainer and loses every assigned member.`}
            </p>
            <button
              type="button"
              className={button}
              disabled={busy}
              aria-describedby={`${id}-role-warning`}
              onClick={() =>
                void act(
                  () => changeRoleAction({ gymId, userId: member.user_id, role: toRole }),
                  toRole === "trainer" ? `${name} is now a trainer.` : `${name} is now a member.`,
                )
              }
            >
              {toRole === "trainer" ? `Yes, make ${name} a trainer` : `Yes, make ${name} a member`}
            </button>
            <button type="button" className={button} onClick={() => setConfirmRole(false)}>
              Cancel
            </button>
          </>
        ) : (
          <button
            type="button"
            className={button}
            disabled={busy || (toRole === "trainer" && member.status !== "active")}
            onClick={() => setConfirmRole(true)}
          >
            {toRole === "trainer" ? "Make trainer" : "Make member"}
          </button>
        )}
      </div>

      <div role="status" aria-live="polite" className="text-sm">
        {done}
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
