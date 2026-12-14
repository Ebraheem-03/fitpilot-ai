import type { AdminAuditEventPage, GymSummary } from "@fitpilot/exercise-contracts";

export type AdminResult = { ok: true } | { ok: false; code: string };
export type RotateResult = { ok: true; joinCode: string } | { ok: false; code: string };
export type AuditPageResult = { ok: true; page: AdminAuditEventPage } | { ok: false; code: string };

export type CreateGymState =
  { status: "idle" } | { status: "created"; gym: GymSummary } | { status: "error"; code: string };
export type AppointState =
  { status: "idle" } | { status: "appointed" } | { status: "error"; code: string };

export const CREATE_IDLE: CreateGymState = { status: "idle" };
export const APPOINT_IDLE: AppointState = { status: "idle" };

/** Rule breaks the API names (409), in plain words; anything else is "try again". */
export const ADMIN_ERRORS: Record<string, string> = {
  role_not_changeable: "Admins can't be changed here, and nor can you yourself.",
  sharing_consent_missing:
    "This member hasn't agreed that the gym's trainers may see their training, so no trainer can be assigned.",
  not_a_trainer_here: "That person isn't an active trainer of this gym.",
  not_a_member: "Only members (not trainers or admins) get a trainer.",
  membership_not_active: "Only an active member can become a trainer.",
  already_in_a_gym: "This user already belongs to another gym.",
  not_found: "Not found. It may have changed; reload the page.",
  invalid: "Check what you entered.",
  unknown: "Something went wrong and nothing was changed. Please try again.",
};

export const message = (code: string) => ADMIN_ERRORS[code] ?? ADMIN_ERRORS.unknown!;
