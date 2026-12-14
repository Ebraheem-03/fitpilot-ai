"use client";

import type { MyGymMembership } from "@fitpilot/exercise-contracts";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { MEMBERSHIP_STATUS_LABELS, SHARING_SCOPE, formatDate } from "@/lib/gym-labels";
import { leaveGymAction } from "./actions";
import { LEAVE_ERROR } from "./state";

const button =
  "rounded-md border border-border px-4 py-2 font-medium hover:bg-surface disabled:opacity-50";

/** The member's gym: its name, their status and trainer, and a way out (two clicks). */
export function MyGymCard({ membership }: { membership: MyGymMembership }) {
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function leave() {
    setBusy(true);
    setError(null);
    const result = await leaveGymAction(membership.gym_id).catch(() => null);
    setBusy(false);
    if (result?.ok) {
      setConfirming(false);
      router.refresh();
    } else setError(LEAVE_ERROR);
  }

  const rows: [string, string][] = [
    ["Your name here", membership.display_name ?? "Not set"],
    ["Membership", MEMBERSHIP_STATUS_LABELS[membership.status]],
    [
      "Your trainer",
      membership.trainer
        ? (membership.trainer.display_name ?? "Assigned")
        : "No trainer assigned yet",
    ],
    ["Joined", formatDate(membership.joined_at)],
  ];
  return (
    <section
      aria-labelledby="my-gym-heading"
      data-testid="my-gym"
      className="flex flex-col gap-3 rounded-xl border border-border p-5"
    >
      <h2 id="my-gym-heading" className="text-lg font-semibold">
        {membership.gym_name}
      </h2>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
        {rows.map(([term, value]) => (
          <div key={term} className="contents">
            <dt className="text-muted">{term}</dt>
            <dd
              className="font-medium"
              data-testid={`my-gym-${term.toLowerCase().replaceAll(" ", "-")}`}
            >
              {value}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-muted">
        {membership.sharing_consented_at
          ? `You agreed on ${formatDate(membership.sharing_consented_at)}: ${SHARING_SCOPE}`
          : "You haven't agreed to share your training, so no trainer can see it."}
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {confirming ? (
          <>
            <p className="w-full text-sm" id="leave-warning">
              Your trainer loses access to your training at once, and your requests to them are
              deleted. Your own plan and workouts stay.
            </p>
            <button
              type="button"
              disabled={busy}
              aria-describedby="leave-warning"
              className={`${button} text-danger`}
              onClick={() => void leave()}
            >
              Yes, leave {membership.gym_name}
            </button>
            <button type="button" className={button} onClick={() => setConfirming(false)}>
              Cancel
            </button>
          </>
        ) : (
          <button type="button" className={button} onClick={() => setConfirming(true)}>
            Leave gym
          </button>
        )}
      </div>
    </section>
  );
}
