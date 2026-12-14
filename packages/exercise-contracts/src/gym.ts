import { z } from "zod";

/**
 * Gym operations (FR-11, ADR-0016): the shapes the admin, trainer and escalation endpoints share
 * (M5 S2–S5). Pydantic mirror: `services/api/app/schemas/gym.py` (parity-tested). Each shape is
 * the minimum the slices agree on; extend a shape by adding fields here first.
 *
 * Privacy (ADR-0016 §1, §6): our DB holds no names or emails (ADR-0007). The only name a gym sees
 * is the `display_name` the member chose when joining. Audit metadata is ids, codes, numbers and
 * booleans only; notes live on escalations and are never logged or audited.
 */

export const GYM_LIMITS = {
  joinCodeLength: 10,
  displayName: { min: 1, max: 40 },
  /** escalation and resolution notes */
  noteLength: 280,
  codeLength: 64,
  auditMetadataKeys: 20,
  auditMetadataList: 50,
} as const;

/** 10 characters without look-alikes (no 0/O, 1/I/L). */
export const JOIN_CODE_PATTERN = /^[A-HJ-KM-NP-Z2-9]{10}$/;

export const USER_ROLES = ["member", "trainer", "gym_admin", "platform_admin"] as const;
export const UserRole = z.enum(USER_ROLES);

export const MEMBERSHIP_STATUSES = ["active", "paused", "cancelled"] as const;
export const MembershipStatus = z.enum(MEMBERSHIP_STATUSES);

/** `users.role` when the actor acted, or `system` (seed script, automatic escalation). */
export const AUDIT_ACTOR_ROLES = [...USER_ROLES, "system"] as const;
export const AuditActorRole = z.enum(AUDIT_ACTOR_ROLES);

/** Who raised an escalation (ADR-0016 §5). */
export const ESCALATION_SOURCES = ["plan_needs_review", "member_request", "trainer"] as const;
export const EscalationSource = z.enum(ESCALATION_SOURCES);

export const ESCALATION_STATUSES = ["open", "acknowledged", "resolved"] as const;
export const EscalationStatus = z.enum(ESCALATION_STATUSES);

const Id = z.string().uuid();
const Timestamp = z.string().datetime({ offset: true });
export const JoinCode = z.string().regex(JOIN_CODE_PATTERN);
export const DisplayName = z
  .string()
  .trim()
  .min(GYM_LIMITS.displayName.min)
  .max(GYM_LIMITS.displayName.max);
/** A fixed code such as `plan_review` or `plan.needs_review`; never free text. */
const Code = z
  .string()
  .regex(/^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$/)
  .max(GYM_LIMITS.codeLength);
const ActionCode = z
  .string()
  .regex(/^[a-z][a-z_]*(\.[a-z][a-z_]*)+$/)
  .max(64);
const TargetType = z
  .string()
  .regex(/^[a-z][a-z_]*$/)
  .max(32);
const Note = z.string().trim().min(1).max(GYM_LIMITS.noteLength);

/** POST /gyms/join: the member enters the gym's code, picks a name for that gym and agrees that
 * the gym's trainers may see their plan, workout summaries and progress (ADR-0016 §1). */
export const GymJoinRequest = z.strictObject({
  join_code: JoinCode,
  display_name: DisplayName,
  sharing_consent: z.literal(true),
});

/** One membership as a gym admin (or the member themself) sees it. */
export const GymMembershipView = z.strictObject({
  id: Id,
  gym_id: Id,
  user_id: Id,
  role: UserRole,
  /** null only for memberships from before display names existed */
  display_name: DisplayName.nullable(),
  status: MembershipStatus,
  /** null: the member has not agreed, so no trainer can see their data */
  sharing_consented_at: Timestamp.nullable(),
  joined_at: Timestamp,
});

export const TrainerAssignmentView = z.strictObject({
  id: Id,
  gym_id: Id,
  trainer_id: Id,
  member_id: Id,
  created_at: Timestamp,
  /** null while active; at most one active assignment per member and gym */
  ended_at: Timestamp.nullable(),
});

const AuditScalar = z.union([z.string().max(64), z.number(), z.boolean(), z.null()]);
/** one flat union (not nested), so the pydantic mirror can match it branch by branch */
const AuditValue = z.union([
  z.string().max(64),
  z.number(),
  z.boolean(),
  z.null(),
  z.array(AuditScalar).max(GYM_LIMITS.auditMetadataList),
]);
/** ids, codes, numbers and booleans only (enforced when written, `services/gym_operations/audit.py`) */
export const AuditMetadata = z
  .record(
    z
      .string()
      .regex(/^[a-z][a-z0-9_]*$/)
      .max(40),
    AuditValue,
  )
  .refine((m) => Object.keys(m).length <= GYM_LIMITS.auditMetadataKeys, {
    message: `at most ${GYM_LIMITS.auditMetadataKeys} keys`,
  });

/** One row of the append-only audit trail (ADR-0016 §6). */
export const AuditEventView = z.strictObject({
  id: Id,
  created_at: Timestamp,
  /** null for the system */
  actor_id: Id.nullable(),
  actor_role: AuditActorRole,
  /** dotted code, e.g. `membership.status_changed` */
  action: ActionCode,
  target_type: TargetType,
  target_id: Id,
  gym_id: Id.nullable(),
  metadata: AuditMetadata,
});

/** A request for human review (ADR-0016 §5), as the assigned trainer sees it. */
export const EscalationView = z.strictObject({
  id: Id,
  gym_id: Id,
  member_id: Id,
  source: EscalationSource,
  reason_code: Code,
  /** the member's or trainer's note; never logged */
  note: Note.nullable(),
  status: EscalationStatus,
  resolution_code: Code.nullable(),
  resolution_note: Note.nullable(),
  /** the plan version it is about, when there is one */
  plan_id: Id.nullable(),
  created_at: Timestamp,
  updated_at: Timestamp,
  resolved_by: Id.nullable(),
  resolved_at: Timestamp.nullable(),
});

export type UserRole = z.infer<typeof UserRole>;
export type MembershipStatus = z.infer<typeof MembershipStatus>;
export type AuditActorRole = z.infer<typeof AuditActorRole>;
export type EscalationSource = z.infer<typeof EscalationSource>;
export type EscalationStatus = z.infer<typeof EscalationStatus>;
export type GymJoinRequest = z.infer<typeof GymJoinRequest>;
export type GymMembershipView = z.infer<typeof GymMembershipView>;
export type TrainerAssignmentView = z.infer<typeof TrainerAssignmentView>;
export type AuditMetadata = z.infer<typeof AuditMetadata>;
export type AuditEventView = z.infer<typeof AuditEventView>;
export type EscalationView = z.infer<typeof EscalationView>;
