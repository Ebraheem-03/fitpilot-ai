import type {
  EscalationReason,
  EscalationResolution,
  EscalationSource,
  EscalationStatus,
  MembershipStatus,
  PlanSource,
  TrainerPlanStatus,
  UserRole,
} from "@fitpilot/exercise-contracts";

/**
 * Words for the gym screens (FR-11), shared by the member, trainer and admin views. Codes from the
 * API are fixed (ADR-0016); anything unknown falls back to the code in plain words, never to an
 * invented meaning.
 */

export const humanCode = (code: string) => code.replaceAll(/[._]/g, " ");

const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
export const formatDate = (iso: string) => DATE.format(new Date(iso));
export const formatDateTime = (iso: string) => DATE_TIME.format(new Date(iso));

/** A member's name as their gym sees it; legacy memberships have none. */
export const nameOrFallback = (name: string | null) => name ?? "Unnamed member";

export const MEMBERSHIP_STATUS_LABELS: Record<MembershipStatus, string> = {
  active: "Active",
  paused: "Paused",
  cancelled: "Cancelled",
};

export const ROLE_LABELS: Record<UserRole, string> = {
  member: "Member",
  trainer: "Trainer",
  gym_admin: "Gym admin",
  platform_admin: "Platform admin",
};

export const REASON_LABELS: Record<EscalationReason, string> = {
  plan_too_hard: "My plan is too hard",
  plan_too_easy: "My plan is too easy",
  pain_or_discomfort: "Pain or discomfort during an exercise",
  technique_question: "A question about technique",
  other: "Something else",
};

/** The same reasons as a trainer reads them. */
export const TRAINER_REASON_LABELS: Record<EscalationReason, string> = {
  plan_too_hard: "Plan too hard",
  plan_too_easy: "Plan too easy",
  pain_or_discomfort: "Pain or discomfort",
  technique_question: "Technique question",
  other: "Other",
};

/** A raised reason, or for a plan that failed the checks, the first check that failed. */
export const reasonLabel = (
  escalation: { source: EscalationSource; reason_code: string },
  labels: Record<EscalationReason, string>,
) =>
  escalation.source === "plan_needs_review"
    ? `Generated plan failed a check (${humanCode(escalation.reason_code)})`
    : (labels[escalation.reason_code as EscalationReason] ?? humanCode(escalation.reason_code));

export const RESOLUTION_LABELS: Record<EscalationResolution, string> = {
  plan_changed: "Plan changed",
  advice_given: "Advice given",
  no_change_needed: "No change needed",
  referred_out: "Referred to a qualified professional",
};
export const resolutionLabel = (code: string) =>
  RESOLUTION_LABELS[code as EscalationResolution] ?? humanCode(code);

/** Where a request stands, as the member reads it. */
export const MEMBER_ESCALATION_STATUS: Record<EscalationStatus, string> = {
  open: "Sent to your trainer",
  acknowledged: "Your trainer has seen it",
  resolved: "Answered",
};

/** Where an escalation stands, as the trainer reads it. */
export const TRAINER_ESCALATION_STATUS: Record<EscalationStatus, string> = {
  open: "Open",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
};

export const ESCALATION_SOURCE_LABELS: Record<EscalationSource, string> = {
  plan_needs_review: "Plan failed the checks",
  member_request: "Asked by the member",
  trainer: "Raised by you",
};

export const TRAINER_PLAN_STATUS_LABELS: Record<TrainerPlanStatus, string> = {
  active: "Active plan",
  needs_review: "Plan needs review",
  none: "No plan yet",
};

/** Who made a plan version, as the trainer reads it. */
export const TRAINER_SOURCE_LABELS: Record<PlanSource, string> = {
  generated: "Generated",
  member_modification: "Changed by the member",
  adjustment_rule: "Rule-based adjustment",
  assistant: "Suggested by the coach assistant",
  trainer: "Changed by trainer",
};

/**
 * Shown when a member raises (or has raised) pain or discomfort. Fixed text, not advice about
 * their body: stop, and see a qualified professional if it continues.
 */
export const SAFETY_NOTICE =
  "Stop the exercise that causes pain. If the pain continues, see a qualified professional, such as a doctor or physiotherapist. FitPilot and your trainer can't assess pain.";

/** What joining a gym shares (ADR-0016 §1), in plain words, next to the consent checkbox. */
export const SHARING_SCOPE =
  "Trainers at this gym can see your training plan, your workout summaries and your progress. They can't see your nutrition plans or your chats with the coach assistant.";
