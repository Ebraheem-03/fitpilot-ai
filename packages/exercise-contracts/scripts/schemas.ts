// The generated artefacts the Python API consumes, as file name -> JSON. Written by
// export-jsonschema.ts; test/generated.test.ts fails when the committed files are stale.
import { z } from "zod";
import {
  AccountDeletionRequest,
  AccountExport,
  AdjustmentSuggestions,
  AuditEventView,
  CUE_RULES,
  ChatConsentGrant,
  ChatConsentStatus,
  CoachConversation,
  CoachConversationSummary,
  CoachMessageRequest,
  CoachReply,
  EscalationResolveRequest,
  EscalationView,
  ExerciseContract,
  GymJoinRequest,
  GymMembershipView,
  MemberEscalationRequest,
  MemberEscalationView,
  PlanModificationRequest,
  IngredientTable,
  MealPlan,
  MealPlanResource,
  NutritionGenerateRequest,
  NutritionGenerateResult,
  NutritionPreferences,
  NutritionPreferencesResource,
  ProgressSummary,
  Recipe,
  SessionEvent,
  SessionEventBatch,
  SessionSummary,
  SystemHealth,
  TrainingPlan,
  TrainerAssignmentView,
  TrainerEscalationRequest,
  TrainerMemberDetail,
  TrainerMemberSummary,
  TrainerPlanModificationRequest,
  TrainingPlanResource,
} from "../src";
import * as gymAdmin from "../src/gym-admin";

export const GENERATED: Record<string, unknown> = {
  "exercise.schema.json": z.toJSONSchema(ExerciseContract),
  "session-event.schema.json": z.toJSONSchema(SessionEvent),
  "session-event-batch.schema.json": z.toJSONSchema(SessionEventBatch),
  "session-summary.schema.json": z.toJSONSchema(SessionSummary),
  // the LLM's output shape (FR-02) and the stored plan the API returns
  "training-plan.schema.json": z.toJSONSchema(TrainingPlan),
  "training-plan-resource.schema.json": z.toJSONSchema(TrainingPlanResource),
  // the member's controlled-modification request (FR-02)
  "plan-modification-request.schema.json": z.toJSONSchema(PlanModificationRequest),
  // FR-08 (ADR-0013): the approved data, what the member states, the LLM's output shape, the
  // stored plan and the generate request/result
  "ingredient-table.schema.json": z.toJSONSchema(IngredientTable),
  "recipe.schema.json": z.toJSONSchema(Recipe),
  "nutrition-preferences.schema.json": z.toJSONSchema(NutritionPreferences),
  "nutrition-preferences-resource.schema.json": z.toJSONSchema(NutritionPreferencesResource),
  "meal-plan.schema.json": z.toJSONSchema(MealPlan),
  "meal-plan-resource.schema.json": z.toJSONSchema(MealPlanResource),
  "nutrition-generate-request.schema.json": z.toJSONSchema(NutritionGenerateRequest),
  "nutrition-generate-result.schema.json": z.toJSONSchema(NutritionGenerateResult),
  // FR-09 (ADR-0014): the coaching assistant's request, reply, saved conversations and consent
  "coach-message-request.schema.json": z.toJSONSchema(CoachMessageRequest),
  "coach-reply.schema.json": z.toJSONSchema(CoachReply),
  "coach-conversation.schema.json": z.toJSONSchema(CoachConversation),
  "coach-conversation-summary.schema.json": z.toJSONSchema(CoachConversationSummary),
  "chat-consent-grant.schema.json": z.toJSONSchema(ChatConsentGrant),
  "chat-consent-status.schema.json": z.toJSONSchema(ChatConsentStatus),
  // FR-10: the progress view and rule-based adjustment suggestions
  "progress-summary.schema.json": z.toJSONSchema(ProgressSummary),
  "adjustment-suggestions.schema.json": z.toJSONSchema(AdjustmentSuggestions),
  // FR-11 (ADR-0016, M5 S2): joining a gym and the gym admin API
  "my-gym-memberships.schema.json": z.toJSONSchema(gymAdmin.MyGymMemberships),
  "my-gym-membership.schema.json": z.toJSONSchema(gymAdmin.MyGymMembership),
  "gym-create-request.schema.json": z.toJSONSchema(gymAdmin.GymCreateRequest),
  "gym-admin-appoint-request.schema.json": z.toJSONSchema(gymAdmin.GymAdminAppointRequest),
  "gym-summary-list.schema.json": z.toJSONSchema(gymAdmin.GymSummaryList),
  "admin-member-page.schema.json": z.toJSONSchema(gymAdmin.AdminMemberPage),
  "membership-status-update.schema.json": z.toJSONSchema(gymAdmin.MembershipStatusUpdate),
  "trainer-assignment-request.schema.json": z.toJSONSchema(gymAdmin.TrainerAssignmentRequest),
  "role-change-request.schema.json": z.toJSONSchema(gymAdmin.RoleChangeRequest),
  "join-code.schema.json": z.toJSONSchema(gymAdmin.JoinCodeView),
  "admin-audit-event-page.schema.json": z.toJSONSchema(gymAdmin.AdminAuditEventPage),
  "gym-analytics.schema.json": z.toJSONSchema(gymAdmin.GymAnalytics),
  // FR-13 (M5 S6): platform-admin system health, aggregates only
  "system-health.schema.json": z.toJSONSchema(SystemHealth),
  // FR-11 (ADR-0016): gym operations shared by the admin, trainer and escalation endpoints
  "gym-join-request.schema.json": z.toJSONSchema(GymJoinRequest),
  "gym-membership.schema.json": z.toJSONSchema(GymMembershipView),
  "trainer-assignment.schema.json": z.toJSONSchema(TrainerAssignmentView),
  "audit-event.schema.json": z.toJSONSchema(AuditEventView),
  "escalation.schema.json": z.toJSONSchema(EscalationView),
  // M5 S3 trainer API and S4 escalations (FR-11, FR-06, FR-10)
  "trainer-member-summary.schema.json": z.toJSONSchema(TrainerMemberSummary),
  "trainer-member-detail.schema.json": z.toJSONSchema(TrainerMemberDetail),
  "trainer-plan-modification-request.schema.json": z.toJSONSchema(TrainerPlanModificationRequest),
  "member-escalation-request.schema.json": z.toJSONSchema(MemberEscalationRequest),
  "trainer-escalation-request.schema.json": z.toJSONSchema(TrainerEscalationRequest),
  "escalation-resolve-request.schema.json": z.toJSONSchema(EscalationResolveRequest),
  "member-escalation.schema.json": z.toJSONSchema(MemberEscalationView),
  // FR-01 (ADR-0007): the account export document and the deletion confirmation
  "account-export.schema.json": z.toJSONSchema(AccountExport),
  "account-deletion-request.schema.json": z.toJSONSchema(AccountDeletionRequest),
  // rule_id -> { exercise_id, measurements }: the API rejects undeclared rules and keys with it
  "cue-rules.json": CUE_RULES,
};

export const serialise = (value: unknown): string => `${JSON.stringify(value, null, 2)}\n`;
