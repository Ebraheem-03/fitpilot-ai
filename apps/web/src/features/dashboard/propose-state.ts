import type { ProposeAdjustmentsFailure } from "@/lib/api-progress";

export type ProposeState =
  | { status: "idle" }
  | { status: "proposed"; planId: string; replayed: boolean }
  | { status: "error"; code: ProposeAdjustmentsFailure | "unknown" };

export const PROPOSE_IDLE: ProposeState = { status: "idle" };
