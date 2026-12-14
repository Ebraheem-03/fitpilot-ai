import { z } from "zod";
import { AuditEventView, DisplayName, MembershipStatus, UserRole } from "./gym";

/**
 * Joining a gym and running it (FR-11, ADR-0016 §1, §2, §6; M5 S2). Pydantic mirror:
 * `services/api/app/schemas/gym_admin.py` (parity-tested).
 *
 * Member side: `POST /gyms/join`, `GET /gyms/me`, `DELETE /gyms/me/{gym_id}`.
 * Gym admin (role `gym_admin` + an active membership of that gym): `/admin/gyms/{gym_id}/…` and
 * `GET /admin/analytics?gym_id=`. Platform admin: `POST /admin/gyms`, `POST /admin/gyms/{id}/admins`.
 *
 * Privacy: an admin sees membership facts and engagement counts only. No profile, nutrition, plan
 * or health fields, and no names beyond the `display_name` each member chose for this gym.
 */

export const GYM_ADMIN_LIMITS = {
  gymName: { min: 1, max: 120 },
  /** members per page of `GET /admin/gyms/{id}/members` */
  memberPage: { default: 100, max: 200 },
  /** events per page of `GET /admin/gyms/{id}/audit-events` */
  auditPage: { default: 50, max: 200 },
  /** engagement window of the member list, days */
  engagementDays: 30,
  /** weeks of `sessions_per_week` in the analytics */
  analyticsWeeks: 8,
} as const;

const Id = z.string().uuid();
const Timestamp = z.string().datetime({ offset: true });
const Count = z.number().int().min(0);

/** Roles a gym admin may give a member of their gym (never an admin role). */
export const ASSIGNABLE_ROLES = ["member", "trainer"] as const;
export const AssignableRole = z.enum(ASSIGNABLE_ROLES);

// --- member side ---------------------------------------------------------------------------------

/** The member's trainer as the member sees them: the name the trainer chose for this gym only. */
export const MyTrainer = z.strictObject({
  /** null only for a trainer membership from before display names existed */
  display_name: DisplayName.nullable(),
  assigned_at: Timestamp,
});

/** One of the caller's own gym memberships (`POST /gyms/join`, `GET /gyms/me`). */
export const MyGymMembership = z.strictObject({
  membership_id: Id,
  gym_id: Id,
  gym_name: z.string().min(1).max(GYM_ADMIN_LIMITS.gymName.max),
  display_name: DisplayName.nullable(),
  status: MembershipStatus,
  /** null: the member hasn't agreed, so no trainer can see their data */
  sharing_consented_at: Timestamp.nullable(),
  joined_at: Timestamp,
  /** null: no active trainer assignment */
  trainer: MyTrainer.nullable(),
});

/** `GET /gyms/me`: at most one membership in M5 (one gym per user). */
export const MyGymMemberships = z.strictObject({
  memberships: z.array(MyGymMembership).max(1),
});

// --- platform admin -------------------------------------------------------------------------------

export const GymCreateRequest = z.strictObject({
  name: z.string().trim().min(GYM_ADMIN_LIMITS.gymName.min).max(GYM_ADMIN_LIMITS.gymName.max),
});

export const GymAdminAppointRequest = z.strictObject({ user_id: Id });

/** A gym in a list: no join code, no members. */
export const GymSummary = z.strictObject({
  id: Id,
  name: z.string().min(1).max(GYM_ADMIN_LIMITS.gymName.max),
  created_at: Timestamp,
});

/** `GET /admin/gyms`: the gyms a gym admin manages, or every gym for a platform admin. */
export const GymSummaryList = z.strictObject({ gyms: z.array(GymSummary) });

// --- gym admin -------------------------------------------------------------------------------------

/** The member's trainer as the gym admin sees them. */
export const AssignedTrainer = z.strictObject({
  trainer_id: Id,
  display_name: DisplayName.nullable(),
  assignment_id: Id,
  assigned_at: Timestamp,
});

/** One row of the admin's member list: membership facts and engagement counts only. */
export const AdminMemberRow = z.strictObject({
  membership_id: Id,
  user_id: Id,
  display_name: DisplayName.nullable(),
  role: UserRole,
  status: MembershipStatus,
  joined_at: Timestamp,
  sharing_consent: z.boolean(),
  trainer: AssignedTrainer.nullable(),
  /** completed workouts recorded in this gym in the last 30 days */
  sessions_last_30_days: Count,
  /** when the last workout recorded in this gym was completed */
  last_workout_at: Timestamp.nullable(),
});

export const AdminMemberPage = z.strictObject({
  members: z.array(AdminMemberRow).max(GYM_ADMIN_LIMITS.memberPage.max),
  total: Count,
  limit: z.number().int().min(1).max(GYM_ADMIN_LIMITS.memberPage.max),
  offset: Count,
});

export const MembershipStatusUpdate = z.strictObject({ status: MembershipStatus });

export const TrainerAssignmentRequest = z.strictObject({ trainer_id: Id });

/** Make a member of the gym a trainer, or a trainer a member again. The role is global
 * (ADR-0007); M5 allows one gym per user, so it applies in that one gym. */
export const RoleChangeRequest = z.strictObject({ role: AssignableRole });

/** `GET` and `POST …/rotate` of `/admin/gyms/{id}/join-code`: shown to the gym's admins only. */
export const JoinCodeView = z.strictObject({
  gym_id: Id,
  join_code: z.string().regex(/^[A-HJ-KM-NP-Z2-9]{10}$/),
});

/** An audit event as the gym admin reads it. `actor_display_name` is resolved when read, and only
 * while the actor is still a member of this gym; otherwise the role is all there is. */
export const AdminAuditEvent = AuditEventView.extend({
  actor_display_name: DisplayName.nullable(),
});

export const AdminAuditEventPage = z.strictObject({
  events: z.array(AdminAuditEvent).max(GYM_ADMIN_LIMITS.auditPage.max),
  /** pass as `before` for the next (older) page; null on the last page */
  next_before: Timestamp.nullable(),
});

export const WeeklySessions = z.strictObject({
  /** Monday, UTC */
  week_start: z.string().date(),
  sessions_completed: Count,
});

/** `GET /admin/analytics?gym_id=`: aggregates only, no per-member rows (blueprint §7). Workouts
 * count only for people who are members of the gym now. */
export const GymAnalytics = z.strictObject({
  gym_id: Id,
  generated_at: Timestamp,
  members_active: Count,
  members_paused: Count,
  members_cancelled: Count,
  /** active memberships whose user has the trainer role */
  trainers: Count,
  /** active members (role member) without an active trainer assignment */
  members_without_trainer: Count,
  /** the last 8 weeks, oldest first, this week last */
  sessions_per_week: z.array(WeeklySessions).length(GYM_ADMIN_LIMITS.analyticsWeeks),
  /** escalations not yet resolved */
  open_escalations: Count,
});

export type AssignableRole = z.infer<typeof AssignableRole>;
export type MyTrainer = z.infer<typeof MyTrainer>;
export type MyGymMembership = z.infer<typeof MyGymMembership>;
export type MyGymMemberships = z.infer<typeof MyGymMemberships>;
export type GymCreateRequest = z.infer<typeof GymCreateRequest>;
export type GymAdminAppointRequest = z.infer<typeof GymAdminAppointRequest>;
export type GymSummary = z.infer<typeof GymSummary>;
export type GymSummaryList = z.infer<typeof GymSummaryList>;
export type AssignedTrainer = z.infer<typeof AssignedTrainer>;
export type AdminMemberRow = z.infer<typeof AdminMemberRow>;
export type AdminMemberPage = z.infer<typeof AdminMemberPage>;
export type MembershipStatusUpdate = z.infer<typeof MembershipStatusUpdate>;
export type TrainerAssignmentRequest = z.infer<typeof TrainerAssignmentRequest>;
export type RoleChangeRequest = z.infer<typeof RoleChangeRequest>;
export type JoinCodeView = z.infer<typeof JoinCodeView>;
export type AdminAuditEvent = z.infer<typeof AdminAuditEvent>;
export type AdminAuditEventPage = z.infer<typeof AdminAuditEventPage>;
export type WeeklySessions = z.infer<typeof WeeklySessions>;
export type GymAnalytics = z.infer<typeof GymAnalytics>;
