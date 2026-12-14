import type { TrainerMemberSummary } from "@fitpilot/exercise-contracts";
import Link from "next/link";
import {
  MEMBERSHIP_STATUS_LABELS,
  TRAINER_PLAN_STATUS_LABELS,
  formatDate,
  nameOrFallback,
} from "@/lib/gym-labels";

/**
 * The trainer's assigned members (FR-11): training facts only. A table on wide screens; on a
 * phone the same table scrolls sideways inside a focusable region (keyboard users can scroll it).
 */
export function MemberList({ members }: { members: TrainerMemberSummary[] }) {
  return (
    <section aria-labelledby="members-heading" className="flex flex-col gap-2">
      <h2 id="members-heading" className="text-lg font-semibold">
        Assigned members
      </h2>
      {members.length === 0 ? (
        <p data-testid="no-members" className="rounded-xl border border-dashed border-border p-5">
          No members are assigned to you yet. Your gym&apos;s admin assigns them; members who
          haven&apos;t agreed to share their training, or whose membership is paused, don&apos;t
          appear here.
        </p>
      ) : (
        <div
          role="region"
          aria-label="Assigned members table (scrolls sideways on small screens)"
          tabIndex={0}
          className="overflow-x-auto rounded-xl border border-border"
        >
          <table className="w-full text-left text-sm" data-testid="trainer-members">
            <thead className="bg-surface text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  Member
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Status
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Last workout
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Workouts (30 days)
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Open escalations
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Plan
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {members.map((m) => (
                <tr key={m.member_id} data-testid="trainer-member-row">
                  <th scope="row" className="px-3 py-2 font-medium">
                    <Link href={`/app/trainer/members/${m.member_id}`} className="underline">
                      {nameOrFallback(m.display_name)}
                    </Link>
                  </th>
                  <td className="px-3 py-2">{MEMBERSHIP_STATUS_LABELS[m.membership_status]}</td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {m.last_completed_at ? formatDate(m.last_completed_at) : "None yet"}
                  </td>
                  <td className="px-3 py-2">{m.sessions_last_30_days}</td>
                  <td className="px-3 py-2">{m.open_escalations}</td>
                  <td className="px-3 py-2">{TRAINER_PLAN_STATUS_LABELS[m.plan_status]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
