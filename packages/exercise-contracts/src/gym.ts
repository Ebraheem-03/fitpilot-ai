import { z } from "zod";
import { ProgressSummary } from "./progress";
import { ExerciseSummary, SessionSummary } from "./session-events";
import {
  MODIFICATION_LIMITS,
  PlanEdit,
  PlanSource,
  PlanStatus,
  TrainingPlanResource,
} from "./training-plan";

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

// --- Trainer API (M5 S3, FR-11, FR-10, FR-02; ADR-0016 §3–§4) ----------------------------------

export const TRAINER_LIMITS = {
  /** completed workout summaries in a member's detail, newest first */
  recentSessions: 10,
  /** plan versions in a member's detail, newest first */
  planVersions: 50,
  /** the window of `sessions_last_30_days` */
  sessionWindowDays: 30,
} as const;

/** Where the member's plan stands for the trainer: `needs_review` when their newest generated
 * version was rejected and nothing replaced it since; `none` without any plan. */
export const TRAINER_PLAN_STATUSES = ["active", "needs_review", "none"] as const;
export const TrainerPlanStatus = z.enum(TRAINER_PLAN_STATUSES);

const Count = z.number().int().min(0);

/** One row of GET /trainer/members: an assigned member. Training data only: never nutrition,
 * allergies, chats, consent records or profile constraints (ADR-0016 §3). */
export const TrainerMemberSummary = z.strictObject({
  member_id: Id,
  gym_id: Id,
  /** the name the member chose for this gym; null only for legacy memberships */
  display_name: DisplayName.nullable(),
  membership_status: MembershipStatus,
  assigned_at: Timestamp,
  /** when their latest workout was completed; null before the first */
  last_completed_at: Timestamp.nullable(),
  sessions_last_30_days: Count,
  /** open or acknowledged escalations of this member in this gym */
  open_escalations: Count,
  plan_status: TrainerPlanStatus,
});

/** One version of the member's plan in the trainer's history view. */
export const PlanVersionSummary = z.strictObject({
  id: Id,
  version: z.number().int().positive(),
  source: PlanSource,
  /** the trainer's, member's, rule's or assistant's stated reason; null for generated versions */
  reason: z.string().min(1).max(MODIFICATION_LIMITS.reasonLength).nullable(),
  created_at: Timestamp,
  status: PlanStatus,
});

/** A completed exercise as a trainer sees it: the member's own summary without their free-text
 * note (M5 review: notes are for the member; sets, ratings and cues are training data). */
export const TrainerExerciseSummary = ExerciseSummary.omit({ note: true });

/** A completed workout as a trainer sees it: `SessionSummary` without any free-text note. */
export const TrainerSessionSummary = SessionSummary.omit({ note: true, exercises: true }).extend({
  exercises: z.array(TrainerExerciseSummary).max(50),
});

/** GET /trainer/members/{member_id}: plan, versions, workout summaries and progress only. */
export const TrainerMemberDetail = z.strictObject({
  member: TrainerMemberSummary,
  /** the active plan (same shape as the member's own plan resource); null when there is none */
  current_plan: TrainingPlanResource.nullable(),
  /** newest first */
  plan_versions: z.array(PlanVersionSummary).max(TRAINER_LIMITS.planVersions),
  /** completed sessions, newest first, without the member's notes */
  recent_sessions: z.array(TrainerSessionSummary).max(TRAINER_LIMITS.recentSessions),
  progress: ProgressSummary,
});

/** POST /trainer/members/{member_id}/plan-modifications (with Idempotency-Key): applied at once
 * as a new active version with `source: trainer` (ADR-0016 §4). The reason is shown to the member
 * ("Changed by your trainer: …"); it is never logged or audited. */
export const TrainerPlanModificationRequest = z.strictObject({
  edits: z.array(PlanEdit).min(MODIFICATION_LIMITS.edits.min).max(MODIFICATION_LIMITS.edits.max),
  reason: z.string().trim().min(1).max(MODIFICATION_LIMITS.reasonLength),
});

// --- Escalations (M5 S4, FR-06, FR-11; ADR-0016 §5) ---------------------------------------------

/** Why a member (or their trainer) asks for a human review. Fixed codes, never free text. */
export const ESCALATION_REASONS = [
  "plan_too_hard",
  "plan_too_easy",
  "pain_or_discomfort",
  "technique_question",
  "other",
] as const;
export const EscalationReason = z.enum(ESCALATION_REASONS);

/** How the trainer closed an escalation. */
export const ESCALATION_RESOLUTIONS = [
  "plan_changed",
  "advice_given",
  "no_change_needed",
  "referred_out",
] as const;
export const EscalationResolution = z.enum(ESCALATION_RESOLUTIONS);

/** POST /escalations ("ask my trainer"). One open request per member and gym: asking again
 * returns the open one. `gym_id` is needed only when the member has trainers in several gyms. */
export const MemberEscalationRequest = z.strictObject({
  reason_code: EscalationReason,
  note: Note.nullable().default(null),
  gym_id: Id.nullable().default(null),
});

/** POST /trainer/escalations: the trainer raises one for an assigned member. */
export const TrainerEscalationRequest = z.strictObject({
  member_id: Id,
  reason_code: EscalationReason,
  note: Note.nullable().default(null),
});

/** POST /trainer/escalations/{id}/resolve */
export const EscalationResolveRequest = z.strictObject({
  resolution_code: EscalationResolution,
  note: Note.nullable().default(null),
});

/** An escalation as the member sees it (GET /escalations/me, POST /escalations). The member's own
 * note and who resolved it are not echoed; `resolution_note` is the trainer's answer to the member
 * and is shown on their own escalations only (never logged or audited).
 * `safety_notice`: the reason was pain or discomfort, so the app tells the member to stop and see
 * a qualified professional (the text lives in the web app; the API carries only this flag). */
export const MemberEscalationView = z.strictObject({
  id: Id,
  gym_id: Id,
  source: EscalationSource,
  reason_code: Code,
  status: EscalationStatus,
  created_at: Timestamp,
  resolution_code: Code.nullable(),
  /** the trainer's answer, once resolved; null without one */
  resolution_note: Note.nullable(),
  resolved_at: Timestamp.nullable(),
  safety_notice: z.boolean(),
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
export type TrainerPlanStatus = z.infer<typeof TrainerPlanStatus>;
export type TrainerMemberSummary = z.infer<typeof TrainerMemberSummary>;
export type PlanVersionSummary = z.infer<typeof PlanVersionSummary>;
export type TrainerMemberDetail = z.infer<typeof TrainerMemberDetail>;
export type TrainerExerciseSummary = z.infer<typeof TrainerExerciseSummary>;
export type TrainerSessionSummary = z.infer<typeof TrainerSessionSummary>;
export type TrainerPlanModificationRequest = z.infer<typeof TrainerPlanModificationRequest>;
export type EscalationReason = z.infer<typeof EscalationReason>;
export type EscalationResolution = z.infer<typeof EscalationResolution>;
export type MemberEscalationRequest = z.infer<typeof MemberEscalationRequest>;
export type TrainerEscalationRequest = z.infer<typeof TrainerEscalationRequest>;
export type EscalationResolveRequest = z.infer<typeof EscalationResolveRequest>;
export type MemberEscalationView = z.infer<typeof MemberEscalationView>;
