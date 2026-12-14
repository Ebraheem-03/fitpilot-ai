import type { AdminAuditEvent, MembershipStatus, UserRole } from "@fitpilot/exercise-contracts";
import {
  MEMBERSHIP_STATUS_LABELS,
  RESOLUTION_LABELS,
  ROLE_LABELS,
  humanCode,
  nameOrFallback,
} from "@/lib/gym-labels";

/** One line per audit event, from its fixed action code and its ids-and-codes metadata. Names
 * are resolved from the current member list; anyone no longer in the gym is "a former member". */
export function describeAudit(
  event: AdminAuditEvent,
  names: ReadonlyMap<string, string | null>,
): string {
  const m = event.metadata;
  const who = (id: unknown) =>
    typeof id === "string" && names.has(id)
      ? nameOrFallback(names.get(id) ?? null)
      : "a former member";
  const status = (s: unknown) => MEMBERSHIP_STATUS_LABELS[s as MembershipStatus] ?? String(s);
  const role = (r: unknown) => ROLE_LABELS[r as UserRole] ?? String(r);
  switch (event.action) {
    case "gym.created":
      return "Created the gym";
    case "gym.admin_appointed":
      return `Appointed ${who(event.target_id)} gym admin`;
    case "gym.join_code_rotated":
      return "Made a new join code";
    case "membership.joined":
      return "Joined the gym";
    case "membership.sharing_consented":
      return "Agreed to share their training with the gym's trainers";
    case "membership.left":
      return "Left the gym";
    case "membership.status_changed":
      return `Changed ${who(m.member_id)}'s status from ${status(m.from_status)} to ${status(m.to_status)}`;
    case "assignment.created":
      return `Assigned ${who(m.trainer_id)} as trainer of ${who(m.member_id)}`;
    case "assignment.ended":
      return `Ended ${who(m.trainer_id)}'s assignment to ${who(m.member_id)}`;
    case "user.role_changed":
      return `Changed ${who(event.target_id)}'s role from ${role(m.from_role)} to ${role(m.to_role)}`;
    case "plan.modified_by_trainer":
      return `Changed ${who(m.member_id)}'s plan`;
    case "escalation.created":
      return `Raised an escalation for ${who(m.member_id)}`;
    case "escalation.acknowledged":
      return `Acknowledged an escalation of ${who(m.member_id)}`;
    case "escalation.resolved":
      return `Resolved an escalation of ${who(m.member_id)}${
        typeof m.resolution_code === "string"
          ? ` (${RESOLUTION_LABELS[m.resolution_code as keyof typeof RESOLUTION_LABELS] ?? humanCode(m.resolution_code)})`
          : ""
      }`;
    default:
      return humanCode(event.action);
  }
}

export function actorLabel(event: AdminAuditEvent): string {
  if (event.actor_role === "system") return "FitPilot";
  return event.actor_display_name ?? ROLE_LABELS[event.actor_role];
}
