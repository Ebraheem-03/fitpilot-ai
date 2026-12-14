import type { MemberEscalationView } from "@fitpilot/exercise-contracts";

/** The member's own request still waiting in this gym (one at a time; the API enforces it). */
export function openRequest(
  requests: MemberEscalationView[],
  gymId: string,
): MemberEscalationView | null {
  return (
    requests.find(
      (r) => r.gym_id === gymId && r.source === "member_request" && r.status !== "resolved",
    ) ?? null
  );
}
