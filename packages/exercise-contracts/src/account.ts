import { z } from "zod";
import { CoachMessage } from "./coach";
import { Equipment } from "./exercise";
import { EscalationView, MembershipStatus, UserRole } from "./gym";
import { MealPlanResource, NutritionPreferencesResource } from "./nutrition";
import { SessionSummary } from "./session-events";
import { TrainingPlanResource } from "./training-plan";

/**
 * Account export and deletion (FR-01, ADR-0007 consequences, M5 S7). Pydantic mirror:
 * `services/api/app/schemas/account.py` (parity-tested).
 *
 * `GET /users/me/export` returns one `AccountExport`: everything FitPilot's database holds about
 * the caller, and nothing about anyone else. Our DB holds no names or emails (ADR-0007): the
 * sign-in identity lives in Supabase Auth. Audit events are not part of the export: they belong
 * to the gyms' trail, hold ids only and outlive the account (ADR-0016 §6).
 *
 * `DELETE /users/me` takes `AccountDeletionRequest` (the literal word DELETE, so a stray call
 * can't erase an account).
 */

export const ACCOUNT_EXPORT_FORMAT_VERSION = 1;
export const ACCOUNT_DELETE_CONFIRMATION = "DELETE";

export const GOALS = [
  "general_fitness",
  "strength",
  "muscle_gain",
  "fat_loss",
  "mobility",
] as const;
export const EXPERIENCE_LEVELS = ["beginner", "intermediate", "advanced"] as const;
export const USER_STATUSES = ["active", "suspended"] as const;
export const SESSION_STATUSES = ["started", "completed"] as const;

const Id = z.string().uuid();
const Timestamp = z.string().datetime({ offset: true });
const Count = z.number().int().nonnegative();

export const AccountDeletionRequest = z.strictObject({
  confirm: z.literal(ACCOUNT_DELETE_CONFIRMATION),
});

/** One agreement the member gave (ADR-0011 §4, ADR-0014 §1); null when not given or withdrawn. */
export const ConsentRecord = z.strictObject({
  consented_at: Timestamp,
  version: z.number().int().positive(),
});

export const ExportedProfile = z.strictObject({
  primary_goal: z.enum(GOALS),
  experience_level: z.enum(EXPERIENCE_LEVELS),
  days_per_week: z.number().int().min(1).max(7).nullable(),
  session_minutes: z.number().int().min(10).max(180).nullable(),
  equipment: z.array(Equipment),
  created_at: Timestamp,
  updated_at: Timestamp,
});

/** How many stored events of each type a session has (the events themselves are measurements). */
export const SessionEventCounts = z.strictObject({
  total: Count,
  rep_completed: Count,
  feedback_shown: Count,
  feedback_acknowledged: Count,
  feedback_dismissed: Count,
  tracking_degraded: Count,
  set_completed: Count,
  set_logged: Count,
  exercise_skipped: Count,
});

export const ExportedWorkoutSession = z.strictObject({
  id: Id,
  status: z.enum(SESSION_STATUSES),
  training_plan_id: Id.nullable(),
  plan_day_index: z.number().int().nonnegative().nullable(),
  /** the gym the session counted towards, if any */
  gym_id: Id.nullable(),
  started_at: Timestamp,
  completed_at: Timestamp.nullable(),
  perceived_difficulty: z.number().int().min(1).max(10).nullable(),
  note: z.string().max(500).nullable(),
  summary: SessionSummary.nullable(),
  event_counts: SessionEventCounts,
});

export const ExportedPerformanceRecord = z.strictObject({
  id: Id,
  session_id: Id,
  gym_id: Id.nullable(),
  exercise_id: z.string().min(1).max(64),
  skipped: z.boolean(),
  tracked: z.boolean(),
  set_count: Count,
  total_reps: Count,
  total_duration_s: Count,
  avg_tracking_confidence: z.number().min(0).max(1).nullable(),
  tracking_degraded_ms: Count,
  cue_count: Count,
  /** rule_id -> times shown */
  cue_counts: z.record(z.string().max(64), Count),
  created_at: Timestamp,
});

/**
 * An escalation in the member's export. The export is the member's full record under the right of
 * access: it keeps the member's own note, the trainer's resolution note and the notes on
 * escalations a trainer raised about them, but never another person's identifier, so no
 * `resolved_by` (the trainer's user id; M5 review, ADR-0016 §5).
 */
export const ExportedEscalation = EscalationView.omit({ resolved_by: true });

/** A saved coaching chat with every stored message, oldest first (ADR-0014). */
export const ExportedCoachConversation = z.strictObject({
  id: Id,
  created_at: Timestamp,
  consent_version: z.number().int().positive(),
  messages: z.array(CoachMessage),
});

export const ExportedGymMembership = z.strictObject({
  gym_id: Id,
  gym_name: z.string().min(1).max(120),
  display_name: z.string().max(40).nullable(),
  status: MembershipStatus,
  joined_at: Timestamp,
  sharing_consented_at: Timestamp.nullable(),
});

export const AccountExport = z.strictObject({
  /** bumped when a section changes shape (an int range, not a literal, so the mirror matches) */
  format_version: z
    .number()
    .int()
    .min(ACCOUNT_EXPORT_FORMAT_VERSION)
    .max(ACCOUNT_EXPORT_FORMAT_VERSION),
  exported_at: Timestamp,
  account: z.strictObject({
    id: Id,
    role: UserRole,
    status: z.enum(USER_STATUSES),
    created_at: Timestamp,
  }),
  profile: ExportedProfile.nullable(),
  consents: z.strictObject({
    tracking_data: ConsentRecord.nullable(),
    chat_storage: ConsentRecord.nullable(),
    /** when the member last deleted all saved chats */
    chat_history_cleared_at: Timestamp.nullable(),
  }),
  /** every version, newest first; a draft held for review shows `plan: null` (never shown) */
  training_plans: z.array(TrainingPlanResource),
  workout_sessions: z.array(ExportedWorkoutSession),
  performance_records: z.array(ExportedPerformanceRecord),
  /** dietary pattern, allergies, excluded foods, budget; null when never saved or cleared */
  nutrition_preferences: NutritionPreferencesResource.nullable(),
  meal_plans: z.array(MealPlanResource),
  coach_conversations: z.array(ExportedCoachConversation),
  gym_memberships: z.array(ExportedGymMembership),
  /** review requests about the member (raised by them, their trainer or the system) */
  escalations: z.array(ExportedEscalation),
});

export type AccountDeletionRequest = z.infer<typeof AccountDeletionRequest>;
export type AccountExport = z.infer<typeof AccountExport>;
export type ExportedEscalation = z.infer<typeof ExportedEscalation>;
