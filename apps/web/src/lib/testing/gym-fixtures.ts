import {
  AdminAuditEvent,
  AdminMemberRow,
  EscalationView,
  GymAnalytics,
  MemberEscalationView,
  MyGymMembership,
  type ProgressSummary,
  TrainerMemberDetail,
  TrainerMemberSummary,
  TrainingPlanResource,
} from "@fitpilot/exercise-contracts";

/** Contract-valid test data for the gym screens (FR-11). Every factory parses with the zod
 * contract, so a fixture can never drift from what the API sends. */

export const GYM = "11111111-1111-4111-8111-111111111111";
export const ADMIN = "22222222-2222-4222-8222-222222222222";
export const TRAINER = "33333333-3333-4333-8333-333333333333";
export const MEMBER = "44444444-4444-4444-8444-444444444444";
export const MEMBER_2 = "55555555-5555-4555-8555-555555555555";
export const ESCALATION = "66666666-6666-4666-8666-666666666666";
export const PLAN = "77777777-7777-4777-8777-777777777777";
export const PLAN_OLD = "88888888-8888-4888-8888-888888888888";
export const SESSION = "99999999-9999-4999-8999-999999999999";
export const AT = "2026-12-10T09:30:00+00:00";

export const myGym = (o: Partial<MyGymMembership> = {}): MyGymMembership =>
  MyGymMembership.parse({
    membership_id: ESCALATION,
    gym_id: GYM,
    gym_name: "Demo Gym",
    display_name: "Sam",
    status: "active",
    sharing_consented_at: AT,
    joined_at: AT,
    trainer: { display_name: "Coach Alex", assigned_at: AT },
    ...o,
  });

export const memberEscalation = (o: Partial<MemberEscalationView> = {}): MemberEscalationView =>
  MemberEscalationView.parse({
    id: ESCALATION,
    gym_id: GYM,
    source: "member_request",
    reason_code: "plan_too_hard",
    status: "open",
    created_at: AT,
    resolution_code: null,
    resolution_note: null,
    resolved_at: null,
    safety_notice: false,
    ...o,
  });

export const memberRow = (o: Partial<AdminMemberRow> = {}): AdminMemberRow =>
  AdminMemberRow.parse({
    membership_id: PLAN,
    user_id: MEMBER,
    display_name: "Sam",
    role: "member",
    status: "active",
    joined_at: AT,
    sharing_consent: true,
    trainer: null,
    sessions_last_30_days: 3,
    last_workout_at: AT,
    ...o,
  });

export const trainerRow = (o: Partial<AdminMemberRow> = {}): AdminMemberRow =>
  memberRow({
    membership_id: PLAN_OLD,
    user_id: TRAINER,
    display_name: "Coach Alex",
    role: "trainer",
    sessions_last_30_days: 0,
    last_workout_at: null,
    ...o,
  });

export const analytics = (o: Partial<GymAnalytics> = {}): GymAnalytics =>
  GymAnalytics.parse({
    gym_id: GYM,
    generated_at: AT,
    members_active: 4,
    members_paused: 1,
    members_cancelled: 0,
    trainers: 1,
    members_without_trainer: 2,
    open_escalations: 1,
    sessions_per_week: [
      "2026-10-19",
      "2026-10-26",
      "2026-11-02",
      "2026-11-09",
      "2026-11-16",
      "2026-11-23",
      "2026-11-30",
      "2026-12-07",
    ].map((week_start, i) => ({ week_start, sessions_completed: i % 3 })),
    ...o,
  });

export const auditEvent = (o: Partial<AdminAuditEvent> = {}): AdminAuditEvent =>
  AdminAuditEvent.parse({
    id: ESCALATION,
    created_at: AT,
    actor_id: ADMIN,
    actor_role: "gym_admin",
    action: "membership.status_changed",
    target_type: "membership",
    target_id: PLAN,
    gym_id: GYM,
    metadata: { member_id: MEMBER, from_status: "active", to_status: "paused" },
    actor_display_name: "Robin",
    ...o,
  });

export const trainerMember = (o: Partial<TrainerMemberSummary> = {}): TrainerMemberSummary =>
  TrainerMemberSummary.parse({
    member_id: MEMBER,
    gym_id: GYM,
    display_name: "Sam",
    membership_status: "active",
    assigned_at: AT,
    last_completed_at: AT,
    sessions_last_30_days: 4,
    open_escalations: 1,
    plan_status: "active",
    ...o,
  });

export const escalation = (o: Partial<EscalationView> = {}): EscalationView =>
  EscalationView.parse({
    id: ESCALATION,
    gym_id: GYM,
    member_id: MEMBER,
    source: "member_request",
    reason_code: "plan_too_hard",
    note: "Mondays are too long.",
    status: "open",
    resolution_code: null,
    resolution_note: null,
    plan_id: null,
    created_at: AT,
    updated_at: AT,
    resolved_by: null,
    resolved_at: null,
    ...o,
  });

export const planResource = (o: Partial<TrainingPlanResource> = {}): TrainingPlanResource =>
  TrainingPlanResource.parse({
    id: PLAN,
    version: 3,
    status: "active",
    prompt_version: "plan-v1",
    model: "test-model",
    created_at: AT,
    validation_issues: [],
    plan: {
      rationale: "A balanced plan.",
      days: [
        {
          day_of_week: "monday",
          focus: "Lower body",
          exercises: [
            {
              exercise_id: "bodyweight_squat",
              sets: 3,
              reps: 10,
              duration_s: null,
              rest_s: 60,
              progression: "Add a rep each week.",
            },
            {
              exercise_id: "plank",
              sets: 2,
              reps: null,
              duration_s: 30,
              rest_s: 45,
              progression: "Add five seconds.",
            },
          ],
        },
      ],
    },
    source: "generated",
    reason: null,
    parent_plan_id: null,
    changes: [],
    decided_at: null,
    ...o,
  });

export const progressSummary = (): ProgressSummary => ({
  weeks: 8,
  since: "2026-10-19T00:00:00+00:00",
  until: AT,
  consistency: {
    sessions_completed: 1,
    active_days: 1,
    target_days_per_week: 1,
    weeks_at_target: 1,
    weeks_detail: [{ week_start: "2026-12-07", sessions_completed: 1 }],
  },
  completion: {
    sessions_started: 1,
    sessions_completed: 1,
    exercises_recorded: 1,
    exercises_skipped: 0,
  },
  exercises: [],
});

export const trainerDetail = (o: Partial<TrainerMemberDetail> = {}): TrainerMemberDetail =>
  TrainerMemberDetail.parse({
    member: trainerMember(),
    current_plan: planResource(),
    plan_versions: [
      {
        id: PLAN,
        version: 3,
        source: "trainer",
        reason: "Shorter Mondays.",
        created_at: AT,
        status: "active",
      },
      {
        id: PLAN_OLD,
        version: 2,
        source: "generated",
        reason: null,
        created_at: "2026-12-01T09:30:00+00:00",
        status: "superseded",
      },
    ],
    recent_sessions: [
      {
        session_id: SESSION,
        started_at: "2026-12-10T09:00:00Z",
        completed_at: "2026-12-10T09:30:00Z",
        exercises: [],
        perceived_difficulty: 6,
        note: null,
      },
    ],
    progress: progressSummary(),
    ...o,
  });
