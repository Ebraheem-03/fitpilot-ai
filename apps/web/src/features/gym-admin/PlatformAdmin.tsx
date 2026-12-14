"use client";

import { GYM_ADMIN_LIMITS, type GymSummary } from "@fitpilot/exercise-contracts";
import { useActionState, useId } from "react";
import { formatDate } from "@/lib/gym-labels";
import { appointGymAdminAction, createGymAction } from "./actions";
import { APPOINT_IDLE, CREATE_IDLE, message } from "./state";

const field = "rounded-md border border-border bg-background px-3 py-2";
const primary =
  "rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60";

/** Platform admin (ADR-0016 §2): create gyms and appoint each gym's admin. No member data. */
export function PlatformAdmin({ gyms }: { gyms: GymSummary[] }) {
  const [created, createAction, creating] = useActionState(createGymAction, CREATE_IDLE);
  const [appointed, appointAction, appointing] = useActionState(
    appointGymAdminAction,
    APPOINT_IDLE,
  );
  const id = useId();
  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby={`${id}-gyms`} className="flex flex-col gap-2">
        <h2 id={`${id}-gyms`} className="text-lg font-semibold">
          Gyms
        </h2>
        {gyms.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border p-5" data-testid="no-gyms">
            No gyms yet. Create the first one below.
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-xl border border-border">
            {gyms.map((g) => (
              <li key={g.id} className="flex flex-wrap justify-between gap-2 px-4 py-2 text-sm">
                <span className="font-medium">{g.name}</span>
                <span className="text-muted">Created {formatDate(g.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <form
        action={createAction}
        aria-labelledby={`${id}-create`}
        aria-busy={creating}
        className="flex flex-col gap-3 rounded-xl border border-border p-5"
      >
        <h2 id={`${id}-create`} className="text-lg font-semibold">
          Create a gym
        </h2>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-name`} className="text-sm font-medium">
            Gym name
          </label>
          <input
            id={`${id}-name`}
            name="name"
            required
            maxLength={GYM_ADMIN_LIMITS.gymName.max}
            className={`${field} w-full max-w-sm`}
          />
        </div>
        <div>
          <button type="submit" disabled={creating} className={primary}>
            Create gym
          </button>
        </div>
        <div role="status" aria-live="polite">
          {created.status === "created" && <p>Created {created.gym.name}.</p>}
          {created.status === "error" && (
            <p role="alert" className="text-danger">
              {message(created.code)}
            </p>
          )}
        </div>
      </form>

      <form
        action={appointAction}
        aria-labelledby={`${id}-appoint`}
        aria-busy={appointing}
        className="flex flex-col gap-3 rounded-xl border border-border p-5"
      >
        <h2 id={`${id}-appoint`} className="text-lg font-semibold">
          Appoint a gym admin
        </h2>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-gym`} className="text-sm font-medium">
            Gym
          </label>
          <select
            id={`${id}-gym`}
            name="gym_id"
            required
            defaultValue=""
            className={`${field} w-fit`}
          >
            <option value="" disabled>
              Choose a gym
            </option>
            {gyms.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-user`} className="text-sm font-medium">
            User id
          </label>
          <input
            id={`${id}-user`}
            name="user_id"
            required
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${id}-user-hint`}
            className={`${field} w-full max-w-md font-mono`}
          />
          <span id={`${id}-user-hint`} className="text-sm text-muted">
            The person&apos;s FitPilot user id. They become the gym&apos;s admin and a member of it.
          </span>
        </div>
        <div>
          <button type="submit" disabled={appointing || gyms.length === 0} className={primary}>
            Appoint gym admin
          </button>
        </div>
        <div role="status" aria-live="polite">
          {appointed.status === "appointed" && <p>Gym admin appointed.</p>}
          {appointed.status === "error" && (
            <p role="alert" className="text-danger">
              {message(appointed.code)}
            </p>
          )}
        </div>
      </form>
    </div>
  );
}
